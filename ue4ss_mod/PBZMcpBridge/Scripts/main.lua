-- Phantom Blade Zero (PBZ) Live State & RPC Bridge for MCP (UE4SS Lua)
-- Single-player state inspection, telemetry snapshots, and safe RPC commands
-- via atomic file-based IPC inside Mods\PBZMcpBridge\ipc\.

local UEHelpers = require("UEHelpers")
local json = require("json")

local BRIDGE_VERSION = "0.5.0"
local MOD_DIR = (debug.getinfo(1, "S").source:gsub("^@", ""):match("^(.*[\\/])") or "") .. "..\\"
local IPC_DIR = MOD_DIR .. "ipc\\"
local STATE_FILE = IPC_DIR .. "state.json"
local INVENTORY_CACHE_FILE = IPC_DIR .. "inventory_cache.json"
local CMD_FILE = IPC_DIR .. "cmd.json"

local function log(fmt, ...)
    print(string.format("[PBZMcpBridge] " .. fmt .. "\n", ...))
end

-- ---------------------------------------------------------------------------
-- Safety & UE4SS helpers
-- ---------------------------------------------------------------------------
local function valid(v)
    if v == nil then return false end
    local ok, res = pcall(function() return v:IsValid() end)
    return ok and res == true
end

local function finite(v)
    return type(v) == "number" and v == v and math.abs(v) < math.huge
end

local function round2(v)
    if not finite(v) then return nil end
    return math.floor(v * 100 + 0.5) / 100
end

local function unwrap(v)
    if v == nil then return nil end
    local ok, inner = pcall(function() return v:get() end)
    if ok and inner ~= nil then return inner end
    return v
end

local function fname_str(v)
    if v == nil then return nil end
    if type(v) == "string" then return v end
    local ok, s = pcall(function() return v:ToString() end)
    return ok and s or nil
end

local function obj_name(o)
    if not valid(o) then return nil end
    local ok, s = pcall(function() return o:GetFullName() end)
    return ok and s or nil
end

local function obj_class_name(o)
    if not valid(o) then return nil end
    local ok, c = pcall(function() return o:GetClass():GetFName():ToString() end)
    return ok and c or nil
end

local cdo_cache = {}
local function get_obj(path)
    local cached = cdo_cache[path]
    if valid(cached) then return cached end
    local ok, found = pcall(StaticFindObject, path)
    if ok and valid(found) then
        cdo_cache[path] = found
        return found
    end
    return nil
end

local cached_pc, next_pc_lookup = nil, 0
local function get_controller()
    if valid(cached_pc) then return cached_pc end
    local now = os.clock()
    if now < next_pc_lookup then return nil end
    next_pc_lookup = now + 2.0
    local ok, pc = pcall(UEHelpers.GetPlayerController)
    if ok and valid(pc) then
        cached_pc = pc
        return pc
    end
    return nil
end

local function get_player()
    local pc = get_controller()
    if not pc then return nil end
    local ok, pawn = pcall(function() return pc.Pawn end)
    if ok and valid(pawn) then return pawn end
    return nil
end

local function get_asc(actor)
    if not valid(actor) then return nil end
    local lib = get_obj("/Script/GameplayAbilities.Default__AbilitySystemBlueprintLibrary")
    if not lib then return nil end
    local ok, asc = pcall(function() return lib:GetAbilitySystemComponent(actor) end)
    return (ok and valid(asc)) and asc or nil
end

local function get_backpack(player)
    if not valid(player) then return nil end
    local sublib = get_obj("/Script/Engine.Default__SubsystemBlueprintLibrary")
    local bp_cls = get_obj("/Script/ProjectPBZ.PBZBackPackSubsystem")
    if not (sublib and bp_cls) then return nil end
    local ok, bp = pcall(function() return sublib:GetWorldSubsystem(player, bp_cls) end)
    return (ok and valid(bp)) and bp or nil
end

local function localize_key(key)
    if not key or key == "" then return nil end
    local pbzlib = get_obj("/Script/ProjectPBZ.Default__PBZBlueprintFunctionLibrary")
    if not pbzlib then return nil end
    local ok, txt = pcall(function() return pbzlib:MakeTextByKey(key):ToString() end)
    return (ok and type(txt) == "string" and txt ~= "") and txt or nil
end

-- ---------------------------------------------------------------------------
-- Atomic file IPC helpers
-- ---------------------------------------------------------------------------
local function write_json_file(path, data)
    local encoded = json.encode(data)
    local tmp = path .. ".tmp"
    local f = io.open(tmp, "wb")
    if f then
        f:write(encoded)
        f:close()
        os.remove(path)
        local ok = os.rename(tmp, path)
        if ok then return true end
        os.remove(tmp)
    end
    -- Fallback direct overwrite if rename raced with reader
    local f2 = io.open(path, "wb")
    if not f2 then return false end
    f2:write(encoded)
    f2:close()
    return true
end

local function read_text_file(path)
    local f = io.open(path, "rb")
    if not f then return nil end
    local content = f:read("*a")
    f:close()
    return content
end

-- ---------------------------------------------------------------------------
-- Value serialization for arbitrary UE properties
-- ---------------------------------------------------------------------------
local function serialize_ue_value(val, depth)
    depth = depth or 0
    if depth > 4 or val == nil then return nil end
    local tv = type(val)
    if tv == "boolean" or tv == "string" then return val end
    if tv == "number" then return finite(val) and round2(val) or nil end
    if tv == "table" then
        local out = {}
        local n = 0
        for k, v in pairs(val) do
            n = n + 1
            if n > 64 then break end
            out[tostring(k)] = serialize_ue_value(v, depth + 1)
        end
        return out
    end

    -- Check FGameplayAttributeData (CurrentValue / BaseValue)
    local ok_attr, cur, base = pcall(function()
        local c = val.CurrentValue
        local b = val.BaseValue
        if type(c) == "number" and type(b) == "number" then
            return c, b
        end
        return nil, nil
    end)
    if ok_attr and finite(cur) and finite(base) then
        return { current = round2(cur), base = round2(base) }
    end

    -- Check FVector (X, Y, Z)
    local ok_vec, vx, vy, vz = pcall(function()
        local x, y, z = val.X, val.Y, val.Z
        if type(x) == "number" and type(y) == "number" and type(z) == "number" then
            return x, y, z
        end
        return nil, nil, nil
    end)
    if ok_vec and finite(vx) and finite(vy) and finite(vz) then
        return { x = round2(vx), y = round2(vy), z = round2(vz) }
    end

    -- Check FRotator (Pitch, Yaw, Roll)
    local ok_rot, rp, ry, rr = pcall(function()
        local p, y, r = val.Pitch, val.Yaw, val.Roll
        if type(p) == "number" and type(y) == "number" and type(r) == "number" then
            return p, y, r
        end
        return nil, nil, nil
    end)
    if ok_rot and finite(rp) and finite(ry) and finite(rr) then
        return { pitch = round2(rp), yaw = round2(ry), roll = round2(rr) }
    end

    -- Check UObject
    if valid(val) then
        return {
            full_name = obj_name(val),
            class = obj_class_name(val),
        }
    end

    -- Check FName / FText
    local s = fname_str(val)
    if s then return s end

    return tostring(val)
end

-- ---------------------------------------------------------------------------
-- Combat event ring buffer (player attacks & skills)
-- ---------------------------------------------------------------------------
local MAX_COMBAT_LOG = 50
local combat_log = {}
local combat_hooked = {}
local last_swing_time, last_skill_time = -1, -1

local ATTACK_HOOKS = {
    "/PBZCombatAsset/Prototypes/Abilities/Base/BP_LightAttack_Base.BP_LightAttack_Base_C:K2_ActivateAbility",
    "/PBZCombatAsset/Prototypes/Abilities/Base/BP_HeavyAttack_Base.BP_HeavyAttack_Base_C:K2_ActivateAbility",
    "/PBZCombatAsset/Prototypes/Abilities/Base/BP_LightAttack_Air_Base.BP_LightAttack_Air_Base_C:K2_ActivateAbility",
    "/PBZCombatAsset/Prototypes/Abilities/Base/BP_HeavyAttack_Air_Base.BP_HeavyAttack_Air_Base_C:K2_ActivateAbility",
    "/MagCombatAbilities/Abilities/BP_ActionAbilityBase_Simple.BP_ActionAbilityBase_Simple_C:K2_ActivateAbility",
    "/MagCombatAbilities/Abilities/BP_ActionAbilityBase_Simple_Air.BP_ActionAbilityBase_Simple_Air_C:K2_ActivateAbility",
}

local SKILL_HOOKS = {
    "/PBZCombatAsset/Prototypes/Abilities/Base/BP_CombatArt_Base.BP_CombatArt_Base_C:K2_ActivateAbility",
    "/PBZCombatAsset/Prototypes/Abilities/Base/BP_ShachiAbility_Base.BP_ShachiAbility_Base_C:K2_ActivateAbility",
    "/PBZCombatAsset/Prototypes/Abilities/Base/BP_ShachiAbility_Base_Martial.BP_ShachiAbility_Base_Martial_C:K2_ActivateAbility",
    "/PBZCombatAsset/Prototypes/Abilities/Base/BP_ShachiAbility_Base_Ranged.BP_ShachiAbility_Base_Ranged_C:K2_ActivateAbility",
}

local function push_combat_event(ev)
    combat_log[#combat_log + 1] = ev
    if #combat_log > MAX_COMBAT_LOG then
        table.remove(combat_log, 1)
    end
end

local function handle_ability_hook(self_param, kind)
    local ok, ability = pcall(unwrap, self_param)
    if not ok or not valid(ability) then return end
    ExecuteInGameThreadWithDelay(1, function()
        pcall(function()
            local player = get_player()
            if not player or not valid(ability) then return end
            local avatar = unwrap(ability:GetAvatarActorFromActorInfo())
            if not valid(avatar) or avatar:GetAddress() ~= player:GetAddress() then return end

            local gs = get_obj("/Script/Engine.Default__GameplayStatics")
            local gtime = gs and gs:GetTimeSeconds(player) or os.clock()
            if gtime < last_swing_time then last_swing_time = -1 end
            if gtime < last_skill_time then last_skill_time = -1 end

            if kind == "attack" then
                if gtime - last_swing_time < 0.10 then return end
                last_swing_time = gtime
            else
                if gtime - last_skill_time < 0.20 then return end
                last_skill_time = gtime
            end

            push_combat_event({
                wall_time = os.time(),
                game_time = round2(gtime),
                kind = kind,
                ability_class = obj_class_name(ability),
                ability_name = obj_name(ability),
            })
        end)
        return false
    end)
end

local function try_register_combat_hooks()
    local missing = 0
    local function attempt(list, kind)
        for _, path in ipairs(list) do
            if not combat_hooked[path] then
                local ok = pcall(function()
                    if not valid(StaticFindObject(path)) then error("not loaded") end
                    RegisterHook(path, function(self_param) handle_ability_hook(self_param, kind) end)
                end)
                if ok then
                    combat_hooked[path] = true
                else
                    missing = missing + 1
                end
            end
        end
    end
    attempt(ATTACK_HOOKS, "attack")
    attempt(SKILL_HOOKS, "skill")
    return missing
end

local function hooked_count()
    local n = 0
    for _ in pairs(combat_hooked) do n = n + 1 end
    return n
end

-- ---------------------------------------------------------------------------
-- Live state readers
-- ---------------------------------------------------------------------------
local function read_actor_health(actor)
    local asc = get_asc(actor)
    if not asc then return nil end
    local basic_cls = get_obj("/Script/CharacterBasics.BasicAttributeSet")
    if not basic_cls then return nil end
    local ok, set = pcall(function() return asc:GetAttributeSet(basic_cls) end)
    if not (ok and valid(set)) then return nil end
    local ok_hp, cur, max_hp, base_hp = pcall(function()
        return set.Health.CurrentValue, set.Health_Max.CurrentValue, set.Health.BaseValue
    end)
    if not (ok_hp and finite(cur) and finite(max_hp)) then return nil end
    local ratio = (max_hp > 0) and (cur / max_hp) or 0
    return {
        current = round2(cur),
        max = round2(max_hp),
        base = round2(base_hp),
        ratio = round2(ratio),
    }
end

local function extract_attribute_set_props(attr_set)
    local props = {}
    if not valid(attr_set) then return props end
    local ok_cls, cls = pcall(function() return attr_set:GetClass() end)
    if not (ok_cls and valid(cls)) then return props end

    local visited = {}
    local cur = cls
    local depth = 0
    while valid(cur) and depth < 8 do
        depth = depth + 1
        local cname = fname_str(cur:GetFName()) or ""
        if cname == "AttributeSet" or cname == "Object" then break end
        pcall(function()
            cur:ForEachProperty(function(prop)
                local pname = fname_str(prop:GetFName())
                if pname and not visited[pname] then
                    visited[pname] = true
                    local ok_val, val = pcall(function() return attr_set[pname] end)
                    if ok_val and val ~= nil then
                        local ser = serialize_ue_value(val, 1)
                        if ser ~= nil then
                            props[pname] = ser
                        end
                    end
                end
            end)
        end)
        local ok_sup, sup = pcall(function() return cur:GetSuperStruct() end)
        cur = (ok_sup and valid(sup)) and sup or nil
    end
    return props
end

local function read_all_attributes(player)
    local asc = get_asc(player)
    if not asc then return {} end
    local sets_out = {}

    -- 1. Try enumerating SpawnedAttributes dynamically
    local seen_addrs = {}
    pcall(function()
        local arr = asc.SpawnedAttributes
        if arr and arr.GetArrayNum then
            local n = arr:GetArrayNum()
            for i = 1, n do
                local attr_set = arr[i]
                if valid(attr_set) then
                    local addr = attr_set:GetAddress()
                    if not seen_addrs[addr] then
                        seen_addrs[addr] = true
                        local cname = obj_class_name(attr_set) or ("AttributeSet_" .. tostring(i))
                        sets_out[cname] = extract_attribute_set_props(attr_set)
                    end
                end
            end
        end
    end)

    -- 2. Always guarantee BasicAttributeSet is included even if SpawnedAttributes wasn't readable
    local basic_cls = get_obj("/Script/CharacterBasics.BasicAttributeSet")
    if basic_cls then
        local ok, set = pcall(function() return asc:GetAttributeSet(basic_cls) end)
        if ok and valid(set) then
            local addr = set:GetAddress()
            if not seen_addrs[addr] then
                seen_addrs[addr] = true
                sets_out["BasicAttributeSet"] = extract_attribute_set_props(set)
            end
        end
    end

    return sets_out
end

local cached_accessories, next_acc_read = {}, 0
local function read_accessories(player, force)
    local now = os.clock()
    if not force and now < next_acc_read then
        return cached_accessories
    end
    next_acc_read = now + 1.0
    local bp = get_backpack(player)
    if not bp then
        cached_accessories = {}
        return cached_accessories
    end
    local ok_slots, slots = pcall(function() return bp:GetCanAssembleAccessoryNum() end)
    if not ok_slots or type(slots) ~= "number" then
        return cached_accessories
    end
    local items = {}
    for i = 0, slots do
        local ok_id, id = pcall(function() return bp:GetAccessoryID(i) end)
        if ok_id then
            local sid = fname_str(id)
            if sid and sid ~= "None" and sid ~= "" then
                local loc_name = nil
                pcall(function()
                    local prop = bp:GetPropData(FName(sid))
                    if prop and prop.ItemName and prop.ItemName.Key then
                        loc_name = localize_key(prop.ItemName.Key)
                    end
                end)
                items[#items + 1] = {
                    slot = i,
                    id = sid,
                    name = loc_name or sid,
                }
            end
        end
    end
    cached_accessories = items
    return items
end

local heartbeat = 0
local cached_ng_cycle = nil

local function build_state_snapshot(include_full_attrs)
    heartbeat = heartbeat + 1
    local snap = {
        bridge_version = BRIDGE_VERSION,
        heartbeat = heartbeat,
        wall_time = os.time(),
        uptime_sec = round2(os.clock()),
        combat_hooks_active = hooked_count(),
        combat_hooks_total = #ATTACK_HOOKS + #SKILL_HOOKS,
        in_world = false,
    }

    local pc = get_controller()
    local player = get_player()
    if not (pc and player) then
        return snap
    end

    snap.in_world = true

    -- World & level metadata
    local gs = get_obj("/Script/Engine.Default__GameplayStatics")
    if gs then
        pcall(function() snap.game_time = round2(gs:GetTimeSeconds(player)) end)
        pcall(function()
            local lvl = gs:GetCurrentLevelName(player, true)
            snap.level_name = fname_str(lvl) or tostring(lvl)
        end)
        pcall(function() snap.time_dilation = round2(gs:GetGlobalTimeDilation(player)) end)
    end
    pcall(function()
        local w = pc:GetWorld()
        if valid(w) then
            snap.world_name = obj_name(w)
            if valid(w.PersistentLevel) then
                snap.persistent_level = obj_name(w.PersistentLevel)
            end
        end
    end)

    -- NG+ cycle count (cached until level changes or forced)
    if cached_ng_cycle == nil or include_full_attrs then
        pcall(function()
            local gsys = FindFirstOf("PBZGameSystem")
            if valid(gsys) then
                cached_ng_cycle = gsys:GetCycleCount()
            end
        end)
    end
    if cached_ng_cycle ~= nil then
        snap.ng_cycle = cached_ng_cycle
    end

    -- Player transform & velocity
    local pinfo = {
        class = obj_class_name(player),
        full_name = obj_name(player),
    }
    pcall(function()
        local loc = player:K2_GetActorLocation()
        if loc then pinfo.location = { x = round2(loc.X), y = round2(loc.Y), z = round2(loc.Z) } end
    end)
    pcall(function()
        local rot = player:K2_GetActorRotation()
        if rot then pinfo.rotation = { pitch = round2(rot.Pitch), yaw = round2(rot.Yaw), roll = round2(rot.Roll) } end
    end)
    pcall(function()
        local vel = player:GetVelocity()
        if vel then
            local spd = math.sqrt(vel.X * vel.X + vel.Y * vel.Y + vel.Z * vel.Z)
            pinfo.velocity = { x = round2(vel.X), y = round2(vel.Y), z = round2(vel.Z), speed = round2(spd) }
        end
    end)
    snap.player = pinfo

    -- Health & attributes
    snap.health = read_actor_health(player)
    if include_full_attrs then
        snap.attribute_sets = read_all_attributes(player)
    end

    -- Equipped accessories
    snap.accessories = read_accessories(player, include_full_attrs)

    -- Tail of combat log (last 8 events in periodic snapshot)
    local tail = {}
    local start_i = math.max(1, #combat_log - 7)
    for i = start_i, #combat_log do
        tail[#tail + 1] = combat_log[i]
    end
    snap.recent_combat = tail

    return snap
end

-- ---------------------------------------------------------------------------
-- RPC Command Handlers
-- ---------------------------------------------------------------------------
local handlers = {}

function handlers.ping()
    return {
        bridge_version = BRIDGE_VERSION,
        heartbeat = heartbeat,
        wall_time = os.time(),
        uptime_sec = round2(os.clock()),
        in_world = get_player() ~= nil,
        combat_hooks_active = hooked_count(),
        combat_hooks_total = #ATTACK_HOOKS + #SKILL_HOOKS,
    }
end

function handlers.get_state(params)
    local full = (params and params.include_attributes ~= false)
    local snap = build_state_snapshot(full)
    write_json_file(STATE_FILE, snap)
    return snap
end

function handlers.get_attributes()
    local player = get_player()
    if not player then return { in_world = false, attribute_sets = {} } end
    return {
        in_world = true,
        health = read_actor_health(player),
        attribute_sets = read_all_attributes(player),
    }
end

function handlers.get_nearby_actors(params)
    local player = get_player()
    if not player then return { in_world = false, actors = {} } end
    local class_name = (params and params.class_name) or "Character"
    local max_dist = (params and tonumber(params.max_distance)) or 5000
    local limit = math.min((params and tonumber(params.limit)) or 30, 100)
    local include_hp = (params and params.include_health ~= false)

    local ploc = player:K2_GetActorLocation()
    local paddr = player:GetAddress()
    local found = FindAllOf(class_name)
    local results = {}

    if found then
        for _, actor in ipairs(found) do
            if valid(actor) and actor:GetAddress() ~= paddr then
                local ok_loc, loc = pcall(function() return actor:K2_GetActorLocation() end)
                if ok_loc and loc and finite(loc.X) then
                    local dx, dy, dz = loc.X - ploc.X, loc.Y - ploc.Y, loc.Z - ploc.Z
                    local dist = math.sqrt(dx * dx + dy * dy + dz * dz)
                    if dist <= max_dist then
                        local entry = {
                            class = obj_class_name(actor),
                            full_name = obj_name(actor),
                            distance = round2(dist),
                            location = { x = round2(loc.X), y = round2(loc.Y), z = round2(loc.Z) },
                        }
                        if include_hp then
                            entry.health = read_actor_health(actor)
                        end
                        results[#results + 1] = entry
                    end
                end
            end
        end
    end

    table.sort(results, function(a, b) return (a.distance or 0) < (b.distance or 0) end)
    if #results > limit then
        local trimmed = {}
        for i = 1, limit do trimmed[i] = results[i] end
        results = trimmed
    end

    return {
        in_world = true,
        class_name = class_name,
        max_distance = max_dist,
        total_matched = #results,
        actors = results,
    }
end

function handlers.find_objects(params)
    local class_name = params and params.class_name
    if not class_name or class_name == "" then
        error("class_name is required")
    end
    local name_filter = params.name_contains and string.lower(tostring(params.name_contains)) or nil
    local limit = math.min(tonumber(params.limit) or 40, 100)
    local found = FindAllOf(class_name)
    local out = {}
    local total = 0
    if found then
        for _, o in ipairs(found) do
            if valid(o) then
                local full = obj_name(o) or ""
                if (not name_filter) or string.find(string.lower(full), name_filter, 1, true) then
                    total = total + 1
                    if #out < limit then
                        local item = {
                            class = obj_class_name(o),
                            full_name = full,
                            address = string.format("0x%X", o:GetAddress()),
                        }
                        pcall(function()
                            local loc = o:K2_GetActorLocation()
                            if loc and finite(loc.X) then
                                item.location = { x = round2(loc.X), y = round2(loc.Y), z = round2(loc.Z) }
                            end
                        end)
                        out[#out + 1] = item
                    end
                end
            end
        end
    end
    return {
        class_name = class_name,
        total_matched = total,
        returned = #out,
        objects = out,
    }
end

local function resolve_target_object(target)
    if target == "player" then return get_player()
    elseif target == "controller" then return get_controller()
    elseif target == "world" then
        local pc = get_controller()
        return pc and pc:GetWorld() or nil
    elseif target == "asc" then return get_asc(get_player())
    elseif target == "backpack" then return get_backpack(get_player())
    elseif type(target) == "string" and target ~= "" then
        local o = StaticFindObject(target)
        if valid(o) then return o end
        local f = FindFirstOf(target)
        if valid(f) then return f end
    end
    return nil
end

function handlers.inspect_object(params)
    local target = (params and params.target) or "player"
    local obj = resolve_target_object(target)
    if not valid(obj) then
        return { found = false, target = target }
    end

    local res = {
        found = true,
        target = target,
        full_name = obj_name(obj),
        class = obj_class_name(obj),
        address = string.format("0x%X", obj:GetAddress()),
    }

    -- Read explicitly requested properties
    if params and type(params.properties) == "table" and #params.properties > 0 then
        local values = {}
        for _, pname in ipairs(params.properties) do
            local ok_v, v = pcall(function() return obj[pname] end)
            if ok_v then
                values[pname] = serialize_ue_value(v, 0)
            else
                values[pname] = { error = tostring(v) }
            end
        end
        res.values = values
    end

    -- Optionally list all UProperties up the class hierarchy
    if params and params.list_properties then
        local prop_list = {}
        local seen = {}
        local max_props = math.min(tonumber(params.max_properties) or 150, 300)
        local cur = obj:GetClass()
        local depth = 0
        while valid(cur) and depth < 10 and #prop_list < max_props do
            depth = depth + 1
            local owner_name = fname_str(cur:GetFName()) or "?"
            pcall(function()
                cur:ForEachProperty(function(prop)
                    if #prop_list >= max_props then return true end
                    local pname = fname_str(prop:GetFName())
                    if pname and not seen[pname] then
                        seen[pname] = true
                        prop_list[#prop_list + 1] = {
                            name = pname,
                            owner = owner_name,
                        }
                    end
                end)
            end)
            local ok_sup, sup = pcall(function() return cur:GetSuperStruct() end)
            cur = (ok_sup and valid(sup)) and sup or nil
        end
        res.properties = prop_list
    end

    return res
end

function handlers.get_item_info(params)
    local item_id = params and params.item_id
    if not item_id or item_id == "" then error("item_id is required") end
    local player = get_player()
    if not player then return { in_world = false } end
    local bp = get_backpack(player)
    if not bp then error("PBZBackPackSubsystem not available") end
    local prop = bp:GetPropData(FName(item_id))
    local key = nil
    pcall(function() key = prop.ItemName.Key end)
    local loc_name = localize_key(key)
    local desc_key = nil
    pcall(function() desc_key = prop.ItemDesc.Key end)
    local loc_desc = localize_key(desc_key)
    return {
        item_id = item_id,
        name_key = key,
        name = loc_name or item_id,
        desc_key = desc_key,
        description = loc_desc,
    }
end

local function read_bp_container_map(bp, field_name, filter_lower, max_items)
    local ok_map, tmap = pcall(function() return bp[field_name] end)
    if not (ok_map and tmap ~= nil) then return nil end
    local ok_fe = pcall(function() return tmap.ForEach end)
    if not (ok_fe and type(tmap.ForEach) == "function") then return nil end

    local items = {}
    local total = 0
    local ok_iter = pcall(function()
        tmap:ForEach(function(k, v)
            local sid = fname_str(unwrap(k))
            if not sid or sid == "" or sid == "None" then return end
            total = total + 1
            if #items >= max_items then return end

            local loc_name = nil
            pcall(function()
                local prop = bp:GetPropData(FName(sid))
                if prop and prop.ItemName and prop.ItemName.Key then
                    loc_name = localize_key(prop.ItemName.Key)
                end
            end)

            local display = loc_name or sid
            if filter_lower then
                local match_id = string.find(string.lower(sid), filter_lower, 1, true)
                local match_name = string.find(string.lower(display), filter_lower, 1, true)
                if not (match_id or match_name) then return end
            end

            local count = nil
            local level = nil
            local soul_tempered = nil

            -- Official PBZBackPackSubsystem:GetWeaponLevel(FName(id), isMain)
            if field_name == "MainWeaponInfos" then
                local ok_lvl, lvl = pcall(function() return bp:GetWeaponLevel(FName(sid), true) end)
                if ok_lvl and type(lvl) == "number" and finite(lvl) then
                    level = math.floor(lvl)
                end
            elseif field_name == "ShaqiWeaponInfos" then
                local ok_lvl, lvl = pcall(function() return bp:GetWeaponLevel(FName(sid), false) end)
                if ok_lvl and type(lvl) == "number" and finite(lvl) then
                    level = math.floor(lvl)
                end
            end

            pcall(function()
                local val = unwrap(v)
                if type(val) == "number" then
                    count = val
                elseif val ~= nil then
                    if type(val.ItemNum) == "number" and finite(val.ItemNum) then count = math.floor(val.ItemNum)
                    elseif type(val.CurNum) == "number" and finite(val.CurNum) then count = math.floor(val.CurNum)
                    elseif type(val.OwnedNum) == "number" and finite(val.OwnedNum) then count = math.floor(val.OwnedNum)
                    elseif type(val.Count) == "number" and finite(val.Count) then count = math.floor(val.Count)
                    elseif type(val.Num) == "number" and finite(val.Num) then count = math.floor(val.Num)
                    elseif type(val.StackCount) == "number" and finite(val.StackCount) then count = math.floor(val.StackCount)
                    elseif type(val.Quantity) == "number" and finite(val.Quantity) then count = math.floor(val.Quantity)
                    end

                    if level == nil then
                        if type(val.WeaponLevel) == "number" and finite(val.WeaponLevel) then
                            level = math.floor(val.WeaponLevel)
                        elseif type(val.ShaChiWeaponLevel) == "number" and finite(val.ShaChiWeaponLevel) then
                            level = math.floor(val.ShaChiWeaponLevel)
                        elseif type(val.AccessoryLevel) == "number" and finite(val.AccessoryLevel) then
                            level = math.floor(val.AccessoryLevel)
                        elseif type(val.MedicineLevel) == "number" and finite(val.MedicineLevel) then
                            level = math.floor(val.MedicineLevel)
                        elseif type(val.CurLevel) == "number" and finite(val.CurLevel) then
                            level = math.floor(val.CurLevel)
                        elseif type(val.Level) == "number" and finite(val.Level) then
                            level = math.floor(val.Level)
                        end
                    end

                    local ok_ss, ss = pcall(function() return val.bAlreadySnapSoul end)
                    if ok_ss and type(ss) == "boolean" then
                        soul_tempered = ss
                    end
                end
            end)

            -- Fallback: query PBZBackPackSubsystem:GetItemNumInfo(FName, outOwned, outMax) for Inventories counts
            if count == nil and field_name == "Inventories" then
                pcall(function()
                    local out_owned, out_max = {}, {}
                    local r1, r2 = bp:GetItemNumInfo(FName(sid), out_owned, out_max)
                    if type(r1) == "number" and finite(r1) and r1 >= 0 then
                        count = math.floor(r1)
                    elseif type(r2) == "number" and finite(r2) and r2 >= 0 then
                        count = math.floor(r2)
                    else
                        for _, k_out in ipairs({ "CurNum", "OwnedNum", "ItemNum", "Num", "OutNum", "OutValue", 1 }) do
                            if type(out_owned[k_out]) == "number" and finite(out_owned[k_out]) then
                                count = math.floor(out_owned[k_out])
                                break
                            end
                        end
                    end
                end)
            end

            items[#items + 1] = {
                id = sid,
                name = display,
                count = count,
                level = level,
                soul_tempered = soul_tempered,
            }
        end)
    end)
    if not ok_iter then return nil end
    return { total = total, returned = #items, items = items }
end

local function read_equipped_slots(bp, getter_names, array_field_names, max_slots)
    local out = {}
    local seen = {}

    -- 1. Try indexed getter methods like GetMainWeaponID(i) / GetShaqiWeaponID(i)
    for _, gname in ipairs(getter_names) do
        local fn_ok = pcall(function() return bp[gname] end)
        if fn_ok and bp[gname] ~= nil then
            for i = 0, max_slots - 1 do
                local ok_id, raw_id = pcall(function() return bp[gname](bp, i) end)
                if ok_id then
                    local sid = fname_str(raw_id)
                    if sid and sid ~= "" and sid ~= "None" and not seen[sid] then
                        seen[sid] = true
                        out[#out + 1] = { slot = i, id = sid }
                    end
                end
            end
            if #out > 0 then return out end
        end
    end

    -- 2. Try TArray<FName> properties on PBZBackPackSubsystem
    for _, fname in ipairs(array_field_names) do
        local ok_arr, arr = pcall(function() return bp[fname] end)
        if ok_arr and arr ~= nil and arr.GetArrayNum then
            local ok_n, n = pcall(function() return arr:GetArrayNum() end)
            if ok_n and type(n) == "number" and n > 0 then
                for i = 1, math.min(n, max_slots) do
                    local sid = fname_str(unwrap(arr[i]))
                    if sid and sid ~= "" and sid ~= "None" and not seen[sid] then
                        seen[sid] = true
                        out[#out + 1] = { slot = i - 1, id = sid }
                    end
                end
                if #out > 0 then return out end
            end
        end
    end

    return out
end

local function read_loadout(player, bp)
    if not (valid(player) and valid(bp)) then
        return {
            equipped_primary = {},
            equipped_phantom_edges = {},
            equipped_accessories = {},
        }
    end

    local eq_primary = read_equipped_slots(
        bp,
        { "GetAssembleMainWeaponID", "GetMainWeaponID", "GetEquipMainWeaponID", "GetNormalWeaponID" },
        { "AssembleMainWeaponIDs", "EquipMainWeaponIDs", "EquippedMainWeapons", "MainWeaponSlots", "CurMainWeaponIDs" },
        4
    )
    local eq_edges = read_equipped_slots(
        bp,
        { "GetAssembleShaqiWeaponID", "GetShaqiWeaponID", "GetShaChiWeaponID", "GetEquipShaqiWeaponID" },
        { "AssembleShaqiWeaponIDs", "EquipShaqiWeaponIDs", "EquippedShaqiWeapons", "ShaqiWeaponSlots", "CurShaqiWeaponIDs" },
        4
    )

    return {
        equipped_primary = eq_primary,
        equipped_phantom_edges = eq_edges,
        equipped_accessories = read_accessories(player, true),
    }
end

local function build_inventory_snapshot(filter_lower, max_per)
    local player = get_player()
    if not player then
        return {
            bridge_version = BRIDGE_VERSION,
            wall_time = os.time(),
            in_world = false,
            containers = {},
            equipped_accessories = {},
        }
    end
    local bp = get_backpack(player)
    if not bp then error("PBZBackPackSubsystem not available") end

    local containers = {}
    local scanned = {}

    -- Always check known PBZ backpack maps first
    for _, fname in ipairs({ "MainWeaponInfos", "ShaqiWeaponInfos", "Accessories", "Inventories", "MedicineInfos", "CraftingRecipes" }) do
        scanned[fname] = true
        local res = read_bp_container_map(bp, fname, filter_lower, max_per)
        if res then containers[fname] = res end
    end

    -- Dynamically discover any additional TMap properties on PBZBackPackSubsystem
    pcall(function()
        local cur = bp:GetClass()
        local depth = 0
        while valid(cur) and depth < 5 do
            depth = depth + 1
            local cname = fname_str(cur:GetFName()) or ""
            if cname == "WorldSubsystem" or cname == "Subsystem" or cname == "Object" then break end
            cur:ForEachProperty(function(prop)
                local pname = fname_str(prop:GetFName())
                if pname and not scanned[pname] then
                    scanned[pname] = true
                    local res = read_bp_container_map(bp, pname, filter_lower, max_per)
                    if res and res.total > 0 then
                        containers[pname] = res
                    end
                end
            end)
            local ok_sup, sup = pcall(function() return cur:GetSuperStruct() end)
            cur = (ok_sup and valid(sup)) and sup or nil
        end
    end)

    local level_name = nil
    local gs = get_obj("/Script/Engine.Default__GameplayStatics")
    if gs then
        pcall(function()
            local lvl = gs:GetCurrentLevelName(player, true)
            level_name = fname_str(lvl) or tostring(lvl)
        end)
    end

    return {
        bridge_version = BRIDGE_VERSION,
        wall_time = os.time(),
        in_world = true,
        level_name = level_name,
        ng_cycle = cached_ng_cycle,
        equipped_accessories = read_accessories(player, true),
        loadout = read_loadout(player, bp),
        containers = containers,
    }
end

function handlers.get_inventory(params)
    local filter_lower = (params and params.filter_text and params.filter_text ~= "")
        and string.lower(tostring(params.filter_text)) or nil
    local max_per = math.min(tonumber(params and params.max_per_container) or 300, 500)
    local snap = build_inventory_snapshot(filter_lower, max_per)
    if snap.in_world and not filter_lower then
        write_json_file(INVENTORY_CACHE_FILE, snap)
    end
    return snap
end

function handlers.get_weapons()
    local snap = build_inventory_snapshot(nil, 500)
    if snap.in_world then
        write_json_file(INVENTORY_CACHE_FILE, snap)
    end
    local main_c = snap.containers and snap.containers.MainWeaponInfos
    local shaqi_c = snap.containers and snap.containers.ShaqiWeaponInfos
    return {
        bridge_version = BRIDGE_VERSION,
        wall_time = snap.wall_time,
        in_world = snap.in_world,
        level_name = snap.level_name,
        ng_cycle = snap.ng_cycle,
        primary_weapons = (main_c and main_c.items) or {},
        phantom_edges = (shaqi_c and shaqi_c.items) or {},
    }
end

function handlers.get_loadout()
    local snap = build_inventory_snapshot(nil, 500)
    if snap.in_world then
        write_json_file(INVENTORY_CACHE_FILE, snap)
    end
    return snap
end

function handlers.check_items_owned(params)
    local item_ids = params and params.item_ids
    if type(item_ids) ~= "table" or #item_ids == 0 then
        error("item_ids array is required")
    end
    local player = get_player()
    if not player then return { in_world = false, results = {} } end
    local bp = get_backpack(player)
    if not bp then error("PBZBackPackSubsystem not available") end

    -- Collect searchable TMap fields on backpack
    local map_fields = {}
    local seen = {}
    for _, fname in ipairs({ "Inventories", "Accessories", "Weapons", "PrimaryWeapons", "ShaChiWeapons", "ShaqiWeapons" }) do
        seen[fname] = true
        local ok_m, m = pcall(function() return bp[fname] end)
        if ok_m and m ~= nil and pcall(function() return m.Contains end) then
            map_fields[#map_fields + 1] = { name = fname, map = m }
        end
    end

    local owned = {}
    local missing = {}
    for _, raw_id in ipairs(item_ids) do
        local sid = tostring(raw_id)
        local found_in = nil
        for _, mf in ipairs(map_fields) do
            local ok_has, has = pcall(function() return mf.map:Contains(FName(sid)) end)
            if ok_has and has == true then
                found_in = mf.name
                break
            end
        end
        if found_in then
            owned[#owned + 1] = { id = sid, container = found_in }
        else
            missing[#missing + 1] = sid
        end
    end

    return {
        in_world = true,
        checked = #item_ids,
        owned_count = #owned,
        missing_count = #missing,
        owned = owned,
        missing = missing,
    }
end

function handlers.get_combat_log(params)
    local limit = math.min(tonumber(params and params.limit) or 30, MAX_COMBAT_LOG)
    local out = {}
    local start_i = math.max(1, #combat_log - limit + 1)
    for i = start_i, #combat_log do
        out[#out + 1] = combat_log[i]
    end
    return {
        combat_hooks_active = hooked_count(),
        combat_hooks_total = #ATTACK_HOOKS + #SKILL_HOOKS,
        count = #out,
        events = out,
    }
end

function handlers.exec_console_command(params)
    local command = params and params.command
    if not command or command == "" then error("command is required") end
    local pc = get_controller()
    if not pc then error("PlayerController not available (not in world)") end
    local world = pc:GetWorld()
    local ks = get_obj("/Script/Engine.Default__KismetSystemLibrary")
    if not (valid(world) and ks) then error("KismetSystemLibrary or World unavailable") end
    ks:ExecuteConsoleCommand(world, tostring(command), pc)
    return { executed = true, command = tostring(command) }
end

function handlers.set_time_dilation(params)
    local scale = tonumber(params and params.scale)
    if not finite(scale) then error("numeric scale is required") end
    scale = math.max(0.05, math.min(5.0, scale))
    local player = get_player()
    if not player then error("Player not in world") end
    local gs = get_obj("/Script/Engine.Default__GameplayStatics")
    if not gs then error("GameplayStatics unavailable") end
    gs:SetGlobalTimeDilation(player, scale)
    return { time_dilation = round2(gs:GetGlobalTimeDilation(player)) }
end

function handlers.teleport_player(params)
    local x = tonumber(params and params.x)
    local y = tonumber(params and params.y)
    local z = tonumber(params and params.z)
    if not (finite(x) and finite(y) and finite(z)) then
        error("numeric x, y, z coordinates are required")
    end
    local player = get_player()
    if not player then error("Player not in world") end
    local ok = player:K2_SetActorLocation({ X = x, Y = y, Z = z }, false, {}, true)
    local loc = player:K2_GetActorLocation()
    return {
        success = ok == true,
        location = loc and { x = round2(loc.X), y = round2(loc.Y), z = round2(loc.Z) } or nil,
    }
end

-- ---------------------------------------------------------------------------
-- Main loops (command RPC @ 100ms, telemetry snapshot @ 500ms, hooks @ 3s)
-- ---------------------------------------------------------------------------
local function poll_command()
    local raw = read_text_file(CMD_FILE)
    if not raw or #raw == 0 then return end
    os.remove(CMD_FILE)

    local ok_dec, req = pcall(json.decode, raw)
    if not ok_dec or type(req) ~= "table" then
        log("failed to decode cmd.json: %s", tostring(req))
        return
    end

    local req_id = tostring(req.id or "unknown")
    local op = tostring(req.op or "")
    local res_file = IPC_DIR .. "res_" .. req_id .. ".json"
    local handler = handlers[op]

    if not handler then
        write_json_file(res_file, {
            id = req_id,
            ok = false,
            error = "unknown operation: " .. op,
        })
        return
    end

    local ok_run, result = pcall(handler, req.params or {})
    if ok_run then
        write_json_file(res_file, {
            id = req_id,
            ok = true,
            result = result,
        })
    else
        write_json_file(res_file, {
            id = req_id,
            ok = false,
            error = tostring(result),
        })
    end
end

-- Start bridge
log("starting v%s (ipc=%s)", BRIDGE_VERSION, IPC_DIR)

-- Command poll loop (fast 100ms)
LoopInGameThreadWithDelay(100, function()
    pcall(poll_command)
    return false
end)

-- Lightweight telemetry snapshot loop (500ms)
LoopInGameThreadWithDelay(500, function()
    pcall(function()
        local snap = build_state_snapshot(false)
        write_json_file(STATE_FILE, snap)
    end)
    return false
end)

-- Periodic offline inventory cache loop (every 10s, or ~3s after entering a new pawn/world)
local inv_last_pawn_addr, inv_next_write = nil, 0
LoopInGameThreadWithDelay(1500, function()
    pcall(function()
        local player = get_player()
        if not player then
            inv_last_pawn_addr = nil
            return
        end
        local now = os.clock()
        local addr = player:GetAddress()
        if addr ~= inv_last_pawn_addr then
            inv_last_pawn_addr = addr
            inv_next_write = now + 3.0
            return
        end
        if now < inv_next_write then return end
        inv_next_write = now + 10.0
        local snap = build_inventory_snapshot(nil, 500)
        if snap.in_world then
            write_json_file(INVENTORY_CACHE_FILE, snap)
        end
    end)
    return false
end)

-- Deferred combat hook registration (cancels cleanly once all hooks bind)
local hook_tries, hook_done, hook_handle = 0, false, nil
local function stop_hook_loop()
    hook_done = true
    if hook_handle and CancelDelayedAction then
        pcall(CancelDelayedAction, hook_handle)
    end
end

hook_handle = LoopInGameThreadWithDelay(3000, function()
    if hook_done then return true end
    hook_tries = hook_tries + 1
    local ok, missing = pcall(try_register_combat_hooks)
    if ok and missing == 0 then
        log("all %d combat hooks registered", hooked_count())
        stop_hook_loop()
    elseif hook_tries >= 200 then
        log("combat hook registration stopped after %d tries (%d hooked)", hook_tries, hooked_count())
        stop_hook_loop()
    end
    return hook_done
end)
