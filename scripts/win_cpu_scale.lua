local VPY_REL_PATH = "vs/MEMC_MVU_LQ_CPU_SCALE.vpy"
local VF_LABEL = "cpuwin"
local ASPECT_LABEL = "cpuaspect"
local DEBOUNCE_SECONDS = 0.25
local PAUSE_BEFORE_SWAP = 0.08
local PAUSE_AFTER_SWAP = 0.08
local MIN_TARGET_H = 16

local vpy_path = mp.find_config_file(VPY_REL_PATH)
if not vpy_path then
    mp.msg.error("win_cpu_scale: 找不到 " .. VPY_REL_PATH)
    return
end
vpy_path = tostring(vpy_path):gsub("\\", "/")

local video_loaded = false
local current_target_h = nil
local pending_target_h = nil
local applying = false
local paused_by_us = false
local update_timer = nil
local swap_timer = nil
local resume_timer = nil

local function build_vf_spec(target_h)
    return string.format(
        '@%s:vapoursynth="%s":1:16:%d,@%s:lavfi=[setsar=1]',
        VF_LABEL, vpy_path, target_h, ASPECT_LABEL)
end

local function cancel_timer(timer)
    if timer then
        timer:kill()
    end
    return nil
end

local function kill_all_timers()
    update_timer = cancel_timer(update_timer)
    swap_timer = cancel_timer(swap_timer)
    resume_timer = cancel_timer(resume_timer)
end

local function get_cpuwin_filter()
    local vf = mp.get_property_native("vf")
    if type(vf) ~= "table" then
        return nil
    end
    for _, f in ipairs(vf) do
        if type(f) == "table" and f.label == VF_LABEL and f.enabled ~= false then
            local name = tostring(f.name or "")
            if name:find("vapoursynth", 1, true) then
                return f
            end
        end
    end
    return nil
end

local function is_cpuwin_vpy_loaded()
    return get_cpuwin_filter() ~= nil
end

local function get_loaded_target_h()
    local filter = get_cpuwin_filter()
    if not filter then
        return nil
    end

    local params = filter.params
    if type(params) == "table" then
        local value = params["user-data"]
        if value == nil then value = params["user_data"] end
        if value == nil then value = params["userdata"] end
        local n = tonumber(value)
        if n then
            return n
        end
    end

    local raw = mp.get_property("vf", "")
    if type(raw) == "string" then
        local segment = raw:match("@cpuwin[^,]*")
        if segment then
            local n = segment:match("user%-data=(%d+)")
            if n then
                return tonumber(n)
            end
        end
    end
    return nil
end

local function get_target_height()
    local dim = mp.get_property_native("osd-dimensions")
    if type(dim) ~= "table" then
        return nil
    end

    local win_h = tonumber(dim.h) or tonumber(mp.get_property_native("osd-height")) or 0
    if win_h <= 0 then
        return nil
    end

    local mt = tonumber(dim.mt) or 0
    local mb = tonumber(dim.mb) or 0
    local video_h = win_h - mt - mb
    if video_h <= 0 then
        video_h = win_h
    end

    local target_h = math.floor(video_h / 2 + 0.5) * 2
    if target_h < MIN_TARGET_H then
        target_h = MIN_TARGET_H
    end
    return target_h
end

local function start_swap(target_h)
    if not is_cpuwin_vpy_loaded() then
        return
    end
    applying = true
    if mp.get_property_native("pause") ~= true then
        paused_by_us = true
        mp.set_property_bool("pause", true)
    else
        paused_by_us = false
    end

    swap_timer = mp.add_timeout(PAUSE_BEFORE_SWAP, function()
        swap_timer = nil
        local spec = build_vf_spec(target_h)
        if mp.commandv("vf", "add", spec) then
            current_target_h = target_h
            mp.msg.info(string.format("win_cpu_scale: target_h=%d", target_h))
        else
            mp.msg.error("win_cpu_scale: 更新滤镜失败: " .. spec)
        end

        resume_timer = mp.add_timeout(PAUSE_AFTER_SWAP, function()
            resume_timer = nil
            if paused_by_us then
                mp.set_property_bool("pause", false)
            end
            paused_by_us = false
            applying = false

            local next_h = pending_target_h
            pending_target_h = nil
            if next_h and is_cpuwin_vpy_loaded() then
                local actual_h = get_loaded_target_h()
                if actual_h then
                    current_target_h = actual_h
                end
                if next_h ~= current_target_h then
                    start_swap(next_h)
                end
            end
        end)
    end)
end

local function apply_window_height()
    update_timer = nil
    if not video_loaded or not is_cpuwin_vpy_loaded() then
        return
    end

    local target_h = get_target_height()
    if not target_h then
        return
    end

    local actual_h = get_loaded_target_h()
    current_target_h = actual_h

    if applying then
        pending_target_h = target_h
        return
    end

    if target_h ~= current_target_h then
        pending_target_h = nil
        start_swap(target_h)
    end
end

local function schedule_update(delay)
    if update_timer then
        return
    end
    if not video_loaded or not is_cpuwin_vpy_loaded() then
        return
    end
    update_timer = mp.add_timeout(delay or DEBOUNCE_SECONDS, apply_window_height)
end

mp.register_event("file-loaded", function()
    video_loaded = true
    current_target_h = nil
    pending_target_h = nil
    if is_cpuwin_vpy_loaded() then
        schedule_update(DEBOUNCE_SECONDS)
    end
end)

mp.register_event("end-file", function()
    video_loaded = false
    pending_target_h = nil
    kill_all_timers()
    if applying and paused_by_us then
        mp.set_property_bool("pause", false)
    end
    applying = false
    paused_by_us = false
    current_target_h = nil
end)

mp.observe_property("osd-dimensions", "native", function(_, dim)
    if video_loaded and is_cpuwin_vpy_loaded() and type(dim) == "table" then
        schedule_update()
    end
end)

mp.observe_property("vo-configured", "native", function()
    if video_loaded and is_cpuwin_vpy_loaded() then
        schedule_update(DEBOUNCE_SECONDS)
    end
end)

mp.observe_property("vf", "native", function()
    if not video_loaded then
        return
    end
    if not is_cpuwin_vpy_loaded() then
        return
    end
    if not applying then
        current_target_h = get_loaded_target_h()
    end
    schedule_update(DEBOUNCE_SECONDS)
end)