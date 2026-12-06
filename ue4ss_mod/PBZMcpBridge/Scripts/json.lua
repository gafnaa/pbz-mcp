-- Minimal zero-dependency JSON encoder/decoder for UE4SS Lua 5.4.
local json = {}

local escape_map = {
    ['"']  = '\\"',
    ['\\'] = '\\\\',
    ['\b'] = '\\b',
    ['\f'] = '\\f',
    ['\n'] = '\\n',
    ['\r'] = '\\r',
    ['\t'] = '\\t',
}

local function escape_str(s)
    return '"' .. s:gsub('[%z\1-\31\\"]', function(c)
        return escape_map[c] or string.format("\\u%04x", c:byte())
    end) .. '"'
end

local function is_array(t)
    local count = 0
    local max_idx = 0
    for k, _ in pairs(t) do
        if type(k) ~= "number" or k < 1 or math.floor(k) ~= k then
            return false, 0
        end
        if k > max_idx then max_idx = k end
        count = count + 1
    end
    if count == 0 then
        return true, 0
    end
    return max_idx == count, max_idx
end

local function encode_val(v, depth)
    if depth > 12 then
        return "null"
    end
    local tv = type(v)
    if tv == "nil" then
        return "null"
    elseif tv == "boolean" then
        return v and "true" or "false"
    elseif tv == "number" then
        if v ~= v or v == math.huge or v == -math.huge then
            return "null"
        end
        if math.type and math.type(v) == "integer" then
            return tostring(v)
        end
        return string.format("%.6g", v)
    elseif tv == "string" then
        return escape_str(v)
    elseif tv == "table" then
        local arr, n = is_array(v)
        local parts = {}
        if arr then
            for i = 1, n do
                parts[i] = encode_val(v[i], depth + 1)
            end
            return "[" .. table.concat(parts, ",") .. "]"
        else
            for k, val in pairs(v) do
                if val ~= nil then
                    parts[#parts + 1] = escape_str(tostring(k)) .. ":" .. encode_val(val, depth + 1)
                end
            end
            return "{" .. table.concat(parts, ",") .. "}"
        end
    else
        return escape_str(tostring(v))
    end
end

function json.encode(v)
    return encode_val(v, 0)
end

-- Decoder
local decode_val

local function skip_ws(str, i)
    local _, next_i = str:find("^[ \t\r\n]*", i)
    return (next_i or (i - 1)) + 1
end

local function decode_string(str, i)
    i = i + 1 -- skip opening quote
    local out = {}
    local len = #str
    while i <= len do
        local c = str:sub(i, i)
        if c == '"' then
            return table.concat(out), i + 1
        elseif c == "\\" then
            local nxt = str:sub(i + 1, i + 1)
            if nxt == '"' or nxt == "\\" or nxt == "/" then
                out[#out + 1] = nxt
                i = i + 2
            elseif nxt == "b" then out[#out + 1] = "\b"; i = i + 2
            elseif nxt == "f" then out[#out + 1] = "\f"; i = i + 2
            elseif nxt == "n" then out[#out + 1] = "\n"; i = i + 2
            elseif nxt == "r" then out[#out + 1] = "\r"; i = i + 2
            elseif nxt == "t" then out[#out + 1] = "\t"; i = i + 2
            elseif nxt == "u" then
                local hex = str:sub(i + 2, i + 5)
                local code = tonumber(hex, 16)
                if code and utf8 and utf8.char then
                    out[#out + 1] = utf8.char(code)
                elseif code and code < 128 then
                    out[#out + 1] = string.char(code)
                else
                    out[#out + 1] = "?"
                end
                i = i + 6
            else
                error("invalid escape sequence at " .. tostring(i))
            end
        else
            out[#out + 1] = c
            i = i + 1
        end
    end
    error("unterminated string")
end

local function decode_number(str, i)
    local s, e = str:find("^-?%d+%.?%d*[eE]?[+-]?%d*", i)
    if not s then error("invalid number at " .. tostring(i)) end
    local num = tonumber(str:sub(s, e))
    if not num then error("invalid number token at " .. tostring(i)) end
    return num, e + 1
end

local function decode_array(str, i)
    i = skip_ws(str, i + 1)
    local res = {}
    if str:sub(i, i) == "]" then
        return res, i + 1
    end
    local idx = 1
    while true do
        local val
        val, i = decode_val(str, i)
        res[idx] = val
        idx = idx + 1
        i = skip_ws(str, i)
        local c = str:sub(i, i)
        if c == "]" then
            return res, i + 1
        elseif c == "," then
            i = skip_ws(str, i + 1)
        else
            error("expected ',' or ']' at " .. tostring(i))
        end
    end
end

local function decode_object(str, i)
    i = skip_ws(str, i + 1)
    local res = {}
    if str:sub(i, i) == "}" then
        return res, i + 1
    end
    while true do
        if str:sub(i, i) ~= '"' then
            error("expected string key at " .. tostring(i))
        end
        local key
        key, i = decode_string(str, i)
        i = skip_ws(str, i)
        if str:sub(i, i) ~= ":" then
            error("expected ':' at " .. tostring(i))
        end
        i = skip_ws(str, i + 1)
        local val
        val, i = decode_val(str, i)
        res[key] = val
        i = skip_ws(str, i)
        local c = str:sub(i, i)
        if c == "}" then
            return res, i + 1
        elseif c == "," then
            i = skip_ws(str, i + 1)
        else
            error("expected ',' or '}' at " .. tostring(i))
        end
    end
end

decode_val = function(str, i)
    i = skip_ws(str, i)
    local c = str:sub(i, i)
    if c == '"' then
        return decode_string(str, i)
    elseif c == "{" then
        return decode_object(str, i)
    elseif c == "[" then
        return decode_array(str, i)
    elseif c == "t" and str:sub(i, i + 3) == "true" then
        return true, i + 4
    elseif c == "f" and str:sub(i, i + 4) == "false" then
        return false, i + 5
    elseif c == "n" and str:sub(i, i + 3) == "null" then
        return nil, i + 4
    elseif c == "-" or (c >= "0" and c <= "9") then
        return decode_number(str, i)
    else
        error("unexpected character '" .. c .. "' at " .. tostring(i))
    end
end

function json.decode(str)
    if type(str) ~= "string" or #str == 0 then
        error("empty JSON input")
    end
    local val, _ = decode_val(str, 1)
    return val
end

return json
