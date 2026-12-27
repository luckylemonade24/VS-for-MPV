### MEMC_MVU_LQ_CPU_SCALE（合并独立脚本）
### CPU 侧统一缩放 + mvutensils LQ 补帧，单 VapourSynth 滤镜
### 规则：
###   源显示高度 > 目标高度：先 CPU Spline36 降分辨率 → MVU 补帧
###   源显示高度 < 目标高度：先原生分辨率 MVU 补帧 → CPU Lanczos(3 taps) 放大
###   源显示高度 = 目标高度：直接 MVU 补帧
### 缩放算法区分方向：放大偏锐（Lanczos 3），缩小偏稳（Spline36，减少振铃）
### 使用 video_in_dw/dh 修正非方形像素（DVD/Anamorphic）：脚本输出方形像素的目标显示尺寸，
### 再由 mpv 的 format:dar=<源DAR> 覆盖 PAR，保证 GPU 最终 1:1 显示，不再让 HQ 缩放器二次放大
### 目标高度优先级：
###   1) TARGET_H > 0：手动强制
###   2) user_data：由 win_cpu_scale.lua 传入当前窗口视频区域高度（像素）
###   3) display_res：没有 Lua 时回退显示器高度
###   4) FALLBACK_H
### 注意：mpv 的 VapourSynth 脚本自身拿不到窗口尺寸；窗口像素由 win_cpu_scale.lua 监听
###       osd-dimensions 后通过第 4 个滤镜参数 user-data 传入。需要固定高度时直接设 TARGET_H

import math
import vapoursynth as vs

core = vs.core

########## 用户选项 ##########
AUTO_DISPLAY = True   # True = 没有 user_data 时用 display_res[1] 作为目标高度
FALLBACK_H   = 1080   # display_res 无效时的目标高度
TARGET_H     = 0      # >0 时强制使用这个高度，忽略 Lua/窗口高度；0 = 自动
FPS_MAX      = 32.0   # 源帧率上限，超过则直通不补帧（但仍按目标高度缩放）
RECAL        = True   # 二次分析（Recalculate）
BLK          = 32     # Analyse 块大小
OVL          = 8      # 块重叠，0 = 关；上限自动夹到 BLK//2
#############################

def get_par_scale():
    """mpv 的 VapourSynth 输出会保留输入 PAR；用 video_in_dw/dh 拆出被 PAR 修正的轴。
    mpv 的 dsize 只会在 p_w > p_h 时拉宽，或在 p_h > p_w 时拉高，所以这里取变化较大的轴。"""
    try:
        sw = float(video_in.width)
        sh = float(video_in.height)
        dw = float(globals().get("video_in_dw", sw))
        dh = float(globals().get("video_in_dh", sh))
    except Exception:
        return 1.0, 1.0
    if sw <= 0 or sh <= 0 or dw <= 0 or dh <= 0:
        return 1.0, 1.0
    dx = dw - sw
    dy = dh - sh
    if abs(dx) > abs(dy) and dx > 0:
        return dw / sw, 1.0
    if abs(dy) > abs(dx) and dy > 0:
        return 1.0, dh / sh
    return 1.0, 1.0

PAR_X, PAR_Y = get_par_scale()
SRC_DISP_H = video_in.height * PAR_Y

def resize_to_height(src, target_h):
    # target_h 是窗口视频区域的显示高度，不是存储像素高度
    src_disp_h = src.height * PAR_Y
    if not target_h or abs(src_disp_h - target_h) < 0.5:
        return src
    src_disp_w = src.width * PAR_X
    dar = src_disp_w / src_disp_h
    # 输出方形像素帧：宽高就是最终显示尺寸；mpv 侧由 format:dar=<源DAR> 清掉原 PAR
    w = round(target_h * dar)
    h = target_h
    if src.format.subsampling_w:
        w -= w % 2
    if src.format.subsampling_h:
        h -= h % 2
    # 放大：Lanczos(3 taps)，比 Bicubic 锐，接近 HQ 的锐度取向；
    # 缩小：Spline36，比 Lanczos 振铃少，避免缩放后线条发虚/发白。
    if target_h > src_disp_h:
        return core.resize.Lanczos(
            src,
            width=w,
            height=h,
            filter_param_a=3,
        )
    return core.resize.Spline36(
        src,
        width=w,
        height=h,
    )

def parse_pos_int(value):
    try:
        n = int(round(float(value)))
        return n if n > 0 else 0
    except Exception:
        return 0

# 目标高度：手动 > 窗口脚本传入的 user_data > 显示器高度 > 1080
target_h = parse_pos_int(TARGET_H)
if not target_h:
    target_h = parse_pos_int(globals().get("user_data", ""))
if not target_h and AUTO_DISPLAY:
    try:
        dr = globals().get("display_res")
        if dr and len(dr) >= 2:
            target_h = parse_pos_int(dr[1])
    except Exception:
        pass
if not target_h:
    target_h = FALLBACK_H
target_h = max(2, target_h - target_h % 2)

fps_in = float(container_fps)
if not math.isfinite(fps_in) or fps_in <= 0:
    raise vs.Error("container_fps 无效(%r)，请用 mpv --container-fps-override=<帧率> 指定" % (container_fps,))

if fps_in > FPS_MAX:
    # 超过上限：不补帧，只做 CPU 缩放
    resize_to_height(video_in, target_h).set_output()
else:
    clip = video_in

    # 1. 像素格式归一
    mvu_ok = (vs.YUV420P8, vs.YUV420P10, vs.YUV422P8, vs.YUV422P10,
              vs.YUV440P8, vs.YUV444P8, vs.YUV444P10)
    if clip.format.id not in mvu_ok:
        clip = core.resize.Bilinear(clip, format=vs.YUV420P10)

    # 2. 按显示高度判断：高分先降；低分不提前放大，留到补帧后再放大
    need_post_upscale = bool(target_h and SRC_DISP_H < target_h - 0.5)
    if target_h and SRC_DISP_H > target_h + 0.5:
        clip = resize_to_height(clip, target_h)

    # 3. 精确帧率
    clip = core.std.AssumeFPS(clip, fpsnum=int(fps_in * 1e6), fpsden=1000000)

    # 4. 补帧
    ovl = max(0, min(OVL, BLK // 2))
    if clip.format.subsampling_w or clip.format.subsampling_h:
        ovl -= ovl % 2
    sup = core.mvu.Super(clip, blksize=BLK, overlap=ovl, pel=1)

    mvbw = core.mvu.Analyse(sup, delta=1,  search=2)
    mvfw = core.mvu.Analyse(sup, delta=-1, search=2)

    if RECAL:
        rblk = BLK // 2
        rovl = max(0, min(ovl, rblk // 2))
        if clip.format.subsampling_w or clip.format.subsampling_h:
            rovl -= rovl % 2
        mvbw, mvfw = core.mvu.Recalculate(sup, [mvbw, mvfw],
                                          thsad=200, blksize=rblk, overlap=rovl,
                                          search=2, searchparam=2, smooth=True)

    out = core.mvu.FlowFPS(clip, sup, [mvbw, mvfw],
                           num=int(fps_in * 2 * 1e6), den=1000000,
                           extramask=True, ml=100.0, blend=True)

    # 5. 低分辨率：补完帧后再放大到目标高度
    if need_post_upscale:
        out = resize_to_height(out, target_h)

    out.set_output()
