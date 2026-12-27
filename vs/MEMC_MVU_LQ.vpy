### MEMC_MVU_LQ —— k7sfunc 同配置的 mvutensils 版
### 需要 VapourSynth R74+ 与 mvutensils 插件（命名空间 mvu）
### 对应原版 k7f.MVT_LQ：blksize 32 / pel 1 / sharp 0 / search 2（旧编号）/ Recalculate thsad 200 blksize 16
### 输出帧率 = container_fps × 2

import vapoursynth as vs
core = vs.core

########## 用户选项 ##########
H_PRE   = 1080     # 预降高度，0 = 不降
FPS_MAX = 32.0     # 源帧率上限，超过直接中止
RECAL   = True     # 二次分析（Recalculate）
BLK     = 32       # Analyse 块大小
OVL     = 0        # 块重叠，0 = 关；想要更稳可设 BLK//2
########## ########## ##########

fps_in = float(container_fps)
if fps_in <= 0:
    fps_in = float(video_in.fps)          # 容器帧率拿不到时退回流的帧率

if fps_in > FPS_MAX:
    raise vs.Error("源帧率 %.3f 超过上限 %.1f，已中止" % (fps_in, FPS_MAX))

clip = video_in

# 1. 像素格式归一 —— 等价 FMT_CTRL(fmt_pix=0)：不在 mpv 直通列表里的转 YUV420P10
mpv_fmt = (vs.YUV420P8, vs.YUV420P10, vs.YUV422P8, vs.YUV422P10,
           vs.YUV410P8, vs.YUV411P8, vs.YUV440P8, vs.YUV444P8, vs.YUV444P10)
if clip.format.id not in mpv_fmt:
    clip = core.resize.Bilinear(clip, format=vs.YUV420P10)

# 2. 预降高度 —— 等价 FMT_CTRL(h_max=1440)，Bicubic 1/3,1/3 保持比例
if H_PRE and clip.height > H_PRE:
    w = round(clip.width * H_PRE / clip.height)
    h = H_PRE
    if clip.format.subsampling_w:
        w -= w % 2
    if clip.format.subsampling_h:
        h -= h % 2
    clip = core.resize.Bicubic(clip, width=w, height=h,
                               filter_param_a=1/3, filter_param_b=1/3)

# 3. 精确帧率 —— 等价原版 AssumeFPS(int(fps*1e6), 1e6)
clip = core.std.AssumeFPS(clip, fpsnum=int(fps_in * 1e6), fpsden=1000000)

# 4. 补帧
#    Super 现在自带按 blksize 的补边，不用再 AddBorders/Crop
sup  = core.mvu.Super(clip, blksize=BLK, overlap=OVL, pel=1, sharp=0)

mvbw = core.mvu.Analyse(sup, delta=1,  search=0)   # 正 delta = 后向
mvfw = core.mvu.Analyse(sup, delta=-1, search=0)   # 负 delta = 前向
# search 编号比 mvtools 整体 -2：旧 2 → 新 0

if RECAL:
    mvbw, mvfw = core.mvu.Recalculate(sup, [mvbw, mvfw],
                                      thsad=200, blksize=BLK // 2, overlap=OVL,
                                      search=0, searchparam=1, smooth=True)

out = core.mvu.FlowFPS(clip, sup, [mvbw, mvfw],
                       num=int(fps_in * 2 * 1e6), den=1000000,
                       extramask=False, ml=100.0, blend=True)
# BlockFPS 在 mvutensils 里已删除，只能用 FlowFPS

out.set_output()
