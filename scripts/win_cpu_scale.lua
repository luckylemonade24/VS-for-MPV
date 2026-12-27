-- win_cpu_scale.lua
-- 监听 mpv 当前窗口的视频区域像素高度，把高度通过 user-data 传给
-- MEMC_MVU_LQ_CPU_SCALE.vpy（按窗口尺寸做 CPU 缩放 + MVU 补帧）。
-- 放置位置：mpv 配置目录下 scripts/win_cpu_scale.lua（mpv 会自动加载）
-- 对应 vf 必须带标签 @cpuwin，并在后面挂一个 setsar=1 清掉 VapourSynth 继承的原 PAR：
--   vf=@cpuwin:vapoursynth="~~/vs/MEMC_MVU_LQ_CPU_SCALE.vpy":1:16:1080,@cpuaspect:lavfi=[setsar=1]

local VPY_REL_PATH = "vs/MEMC_MVU_LQ_CPU_SCALE.vpy"
local VF_LABEL = "cpuwin"
local DEBOUNCE_SECONDS = 0.25
local MIN_TARGET_H = 16

local vpy_path = mp.find_config_file(VPY_REL_PATH)
if not vpy_path then
    mp.msg.error("win_cpu_scale: 找不到 " .. VPY_REL_PATH ..
                 "（请放在 mpv 配置目录的 vs/ 下）")
    return
end
vpy_path = tostring(vpy_path):gsub("\\", "/")

local last_target_h = -1
local resize_timer = nil

local function build_vf_spec(target_h)
    return string.format('@%s:vapoursynth="%s":1:16:%d',
                         VF_LABEL, vpy_path, target_h)
end

local function apply_window_height()
    resize_timer = nil

    local dim = mp.get_property_native("osd-dimensions")
    if type(dim) ~= "table" then
        return
    end

    local win_w = tonumber(dim.w) or tonumber(mp.get_property_native("osd-width")) or 0
    local win_h = tonumber(dim.h) or tonumber(mp.get_property_native("osd-height")) or 0
    if win_w <= 0 or win_h <= 0 then
        return
    end

    -- osd-dimensions 的 mt/mb/ml/mr 是窗口内视频区域之外的边距。
    -- 去掉边距后才是实际显示视频区域的像素尺寸。
    local ml = tonumber(dim.ml) or 0
    local mr = tonumber(dim.mr) or 0
    local mt = tonumber(dim.mt) or 0
    local mb = tonumber(dim.mb) or 0
    local video_w = win_w - ml - mr
    local video_h = win_h - mt - mb
    if video_w <= 0 or video_h <= 0 then
        video_w, video_h = win_w, win_h
    end

    -- 目标高度对齐到偶数，避免 YUV 4:2:0 下锯齿/奇数高度问题
    local target_h = math.floor(video_h / 2 + 0.5) * 2
    if target_h < MIN_TARGET_H then
        target_h = MIN_TARGET_H
    end

    if target_h == last_target_h then
        return
    end

    local vf_spec = build_vf_spec(target_h)
    local ok = mp.commandv("vf", "add", vf_spec)
    if ok then
        last_target_h = target_h
        mp.msg.info(string.format(
            "win_cpu_scale: window=%dx%d video=%dx%d target_h=%d",
            win_w, win_h, video_w, video_h, target_h))
        mp.osd_message(string.format("CPU缩放目标高度: %d", target_h), 1)
    else
        mp.msg.error("win_cpu_scale: 更新滤镜失败: " .. vf_spec)
        mp.osd_message("win_cpu_scale: 滤镜更新失败，查看 mpv.log", 3)
    end
end

local function schedule_update(delay)
    if resize_timer then
        resize_timer:kill()
        resize_timer = nil
    end
    resize_timer = mp.add_timeout(delay or DEBOUNCE_SECONDS, apply_window_height)
end

-- osd-width / osd-height 是窗口实际像素尺寸，不能从 VapourSynth 里直接读，
-- 但 Lua 侧可以监听；窗口拖动过程中防抖，停下来后再重建滤镜链。
mp.observe_property("osd-width", "native", function() schedule_update() end)
mp.observe_property("osd-height", "native", function() schedule_update() end)
mp.observe_property("vo-configured", "native", function() schedule_update(0) end)
mp.register_event("file-loaded", function() schedule_update(0) end)

-- 启动时尝试一次
schedule_update(0)