"""把大招镜头 AnimationClip（Cinemachine 虚拟相机）解码为逐帧 JSON，供 Blender 脚本使用。

用法：python dump_camera.py <含镜头 clip 的 bundle> <输出 json>
坐标保持 Unity 原值（左手系、Y 向上，单位米），转换在 Blender 侧完成。
"""
import json
import struct
import sys
import zlib

import UnityPy

import config as C

FOV_HASH = zlib.crc32(b"m_Lens.FieldOfView")


def streamed_frames(data):
    """StreamedClip：每帧 time + keyCount + keyCount 个 (curveIndex, 三次系数 a,b,c,d)。"""
    raw = struct.pack(f"<{len(data)}I", *data)
    pos, frames = 0, []
    while pos < len(raw):
        time, count = struct.unpack_from("<fI", raw, pos)
        pos += 8
        keys = []
        for _ in range(count):
            index, a, b, c, d = struct.unpack_from("<i4f", raw, pos)
            pos += 20
            keys.append((index, a, b, c, d))
        frames.append((time, keys))
    return frames


def sample(frames, curve_count, times):
    """每条曲线在两个关键帧之间是 ((a*t+b)*t+c)*t+d，t 为距左关键帧的时间。"""
    segments = [[] for _ in range(curve_count)]
    for time, keys in frames:
        for index, a, b, c, d in keys:
            if 0 <= index < curve_count:
                segments[index].append((time, a, b, c, d))
    values = []
    for t in times:
        row = []
        for segs in segments:
            pick = segs[0]
            for seg in segs:
                if seg[0] <= t:
                    pick = seg
                else:
                    break
            dt = t - pick[0]
            row.append(((pick[1] * dt + pick[2]) * dt + pick[3]) * dt + pick[4])
        values.append(row)
    return values


def main():
    bundle, out = sys.argv[1], sys.argv[2]
    UnityPy.config.FALLBACK_UNITY_VERSION = C.UNITY_FALLBACK_VERSION
    env = UnityPy.load(bundle)
    clip = next(o.read() for o in env.objects if o.type.name == "AnimationClip")
    muscle = clip.m_MuscleClip
    streamed = muscle.m_Clip.data.m_StreamedClip
    layout = []
    for binding in clip.m_ClipBindingConstant.genericBindings:
        if binding.typeID == 4 and binding.attribute == 1:
            layout += ["px", "py", "pz"]
        elif binding.typeID == 4 and binding.attribute == 2:
            layout += ["qx", "qy", "qz", "qw"]
        elif binding.typeID == 4 and binding.attribute == 3:
            layout += ["sx", "sy", "sz"]
        elif binding.attribute == FOV_HASH:
            layout.append("fov")
        else:
            layout.append(f"unk_{binding.typeID}_{binding.attribute}")
    if len(layout) != streamed.curveCount:
        sys.exit(f"曲线数不符：绑定 {len(layout)}，StreamedClip {streamed.curveCount}")
    rate = clip.m_SampleRate
    count = round((muscle.m_StopTime - muscle.m_StartTime) * rate) + 1
    times = [muscle.m_StartTime + i / rate for i in range(count)]
    rows = sample(streamed_frames(streamed.data), streamed.curveCount, times)
    result = {"name": clip.m_Name, "fps": rate, "layout": layout,
              "frames": [dict(zip(layout, (round(v, 6) for v in row))) for row in rows]}
    with open(out, "w", encoding="utf-8") as f:
        json.dump(result, f)
    print(f"{clip.m_Name}: {count} 帧 @ {rate} fps，曲线 {layout}")
    for i in (0, count // 2, count - 1):
        print(i, {k: round(v, 3) for k, v in result["frames"][i].items()})


if __name__ == "__main__":
    main()
