import React from "react";
import {
  AbsoluteFill,
  interpolate,
  spring,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import timing from "./timing.json";

/**
 * 参考组件示例（对齐同目录 SPEC.md 与 timing.json）：
 * 1. 遵循「无卡片框」档案纸媒版式：不用圆角塑料卡，也不堆直角纯白边框文字卡；
 * 2. 拆轨阻尼：位移用主力配方 (380/31)，透明度与裁切用临界阻尼 (200/29)，不裸调无参弹簧；
 * 3. Cue 驱动：所有状态切换绑定 timing.json.cues 的真实帧号，不用 2% 微缩放凑静帧；
 * 4. 确定性肌理：12fps 阶梯切换固定 seed 的纸纹叠加 + 轻暗角，全程逐帧确定；
 * 5. 真实函数曲线：用解析二阶阻尼响应方程直接绘制过冲对比，不画占位假曲线；
 * 6. 零标点气口字幕：按 timing.json.blocks[].subs 精确起止显示，无贴边黑底条。
 */

const PALETTE = {
  bg: "#F3EFE6",
  ink: "#181614",
  muted: "#5C564B",
  mechanism: "#146C53",
  warning: "#C93B2B",
  accent: "#E8AC3A",
} as const;

const MOVE_SPRING = { mass: 1, stiffness: 380, damping: 31 };
const CRITICAL_SPRING = { mass: 1, stiffness: 200, damping: 29 };
const GRAIN_SEEDS = [11, 29, 47] as const;

/** 解析计算单位阶跃下欠阻尼二阶系统响应，用于真实绘制物理阻尼对比曲线。 */
function dampedStep(t: number, zeta: number, omegaN: number): number {
  if (t <= 0) return 0;
  const wd = omegaN * Math.sqrt(Math.max(1e-4, 1 - zeta * zeta));
  const env = Math.exp(-zeta * omegaN * t);
  const phi = Math.atan2(Math.sqrt(Math.max(1e-4, 1 - zeta * zeta)), zeta);
  return 1 - (env / Math.sqrt(Math.max(1e-4, 1 - zeta * zeta))) * Math.sin(wd * t + phi);
}

function buildCurvePoints(
  zeta: number,
  omegaN: number,
  progress: number,
  x0: number,
  y0: number,
  width: number,
  height: number,
): string {
  const steps = 48;
  const maxIdx = Math.max(1, Math.round(steps * Math.min(1, Math.max(0, progress))));
  const pts: string[] = [];
  for (let i = 0; i <= maxIdx; i++) {
    const u = i / steps;
    const val = dampedStep(u * 1.1, zeta, omegaN);
    const x = x0 + u * width;
    const y = y0 + height - val * (height * 0.72);
    pts.push(`${x.toFixed(1)},${y.toFixed(1)}`);
  }
  return pts.join(" ");
}

/** 12fps 确定性纸纹肌理 + 极轻四角暗角（useCurrentFrame 下沉到叶子组件）。 */
const PaperGrainOverlay: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const stepIndex = Math.floor((frame / fps) * 12) % GRAIN_SEEDS.length;
  const seed = GRAIN_SEEDS[stepIndex];

  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      <svg width="100%" height="100%" style={{ opacity: 0.06 }}>
        <filter id="paper-grain-filter">
          <feTurbulence
            type="fractalNoise"
            baseFrequency="0.78"
            numOctaves={2}
            seed={seed}
          />
          <feColorMatrix type="saturate" values="0" />
        </filter>
        <rect width="100%" height="100%" filter="url(#paper-grain-filter)" />
      </svg>
      <AbsoluteFill
        style={{
          background:
            "radial-gradient(ellipse at center, rgba(24,22,20,0) 64%, rgba(24,22,20,0.08) 100%)",
        }}
      />
    </AbsoluteFill>
  );
};

/** 零标点气口字幕层：严格按 timing.json.blocks[].subs 毫秒级时间轴切换。 */
const SubtitleBar: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const sec = frame / fps;

  let activeText = "";
  let activeStart = 0;
  for (const blk of timing.blocks) {
    for (const sub of blk.subs) {
      if (sec >= sub.start && sec < sub.end) {
        activeText = sub.text;
        activeStart = sub.start;
        break;
      }
    }
    if (activeText) break;
  }

  if (!activeText) return null;
  const localF = Math.max(0, frame - Math.round(activeStart * fps));
  const opacity = spring({ frame: localF, fps, config: CRITICAL_SPRING });

  return (
    <div
      style={{
        position: "absolute",
        left: 96,
        right: 96,
        bottom: 68,
        display: "flex",
        justifyContent: "center",
        opacity,
      }}
    >
      <div
        style={{
          padding: "10px 26px",
          backgroundColor: "rgba(24, 22, 20, 0.86)",
          color: "#F8F6F1",
          fontSize: 44,
          fontWeight: 600,
          letterSpacing: 1.5,
          lineHeight: 1.25,
        }}
      >
        {activeText}
      </div>
    </div>
  );
};

/** 机制对比图：根据 timing.json.cues 的关键词帧号分阶段绘制物理曲线与聚焦标尺。 */
const DampingMechanismChart: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const cues = timing.cues;

  // 第一阶段：反例（默认 spring 阻尼比 0.50，16.3% 过冲）在 overshoot 关键词帧绘制
  const badProgress = spring({
    frame: Math.max(0, frame - cues.overshoot),
    fps,
    config: CRITICAL_SPRING,
  });

  // 第二阶段：校准主力配方（380/31，阻尼比 0.80，1.5% 过冲）在 damped_compare 帧绘制
  const goodProgress = spring({
    frame: Math.max(0, frame - cues.damped_compare),
    fps,
    config: CRITICAL_SPRING,
  });

  // 第三阶段：高潮总结标尺在 decouple_opacity 帧出现
  const climaxReveal = spring({
    frame: Math.max(0, frame - cues.decouple_opacity),
    fps,
    config: MOVE_SPRING,
  });
  const climaxOpacity = spring({
    frame: Math.max(0, frame - cues.decouple_opacity),
    fps,
    config: CRITICAL_SPRING,
  });

  const x0 = 60;
  const y0 = 36;
  const chartW = 1480;
  const chartH = 420;
  const targetY = y0 + chartH - chartH * 0.72;
  const badPoints = buildCurvePoints(0.5, 10, badProgress, x0, y0, chartW, chartH);
  const goodPoints = buildCurvePoints(0.8, 19.5, goodProgress, x0, y0, chartW, chartH);

  // 12fps 拍二红笔圈注：标注过冲峰值，仅圈注降帧，正文保持 30fps
  const peakHighlightAlpha = interpolate(frame, [cues.overshoot + 18, cues.overshoot + 28], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const steppedFrame = Math.floor(frame / 2.5) * 2.5;
  const handOffset = ((steppedFrame % 5) - 2) * 0.6;

  return (
    <div style={{ position: "relative", marginTop: 32 }}>
      <svg width={1600} height={490} viewBox="0 0 1600 490">
        {/* 极细工程坐标与目标参考线（无卡片边框，靠发丝线立空间） */}
        <line x1={x0} y1={y0 + chartH} x2={x0 + chartW} y2={y0 + chartH} stroke={PALETTE.muted} strokeWidth={1.5} />
        <line x1={x0} y1={y0} x2={x0} y2={y0 + chartH} stroke={PALETTE.muted} strokeWidth={1.5} />
        <line
          x1={x0}
          y1={targetY}
          x2={x0 + chartW}
          y2={targetY}
          stroke={PALETTE.muted}
          strokeWidth={1.2}
          strokeDasharray="8 8"
          opacity={0.7}
        />
        <text x={x0 + chartW - 150} y={targetY - 12} fill={PALETTE.muted} fontSize={24}>
          目标位置 1.00
        </text>

        {/* 反例曲线：默认 spring() 16.3% 过冲 */}
        {frame >= cues.overshoot && (
          <polyline
            fill="none"
            stroke={PALETTE.warning}
            strokeWidth={5}
            strokeLinecap="round"
            points={badPoints}
          />
        )}

        {/* 12fps 手绘感过冲峰值圈注 */}
        {peakHighlightAlpha > 0 && (
          <g opacity={peakHighlightAlpha} transform={`translate(${handOffset}, ${-handOffset})`}>
            <ellipse
              cx={x0 + chartW * 0.33}
              cy={targetY - chartH * 0.115}
              rx={78}
              ry={34}
              fill="none"
              stroke={PALETTE.warning}
              strokeWidth={3.5}
              strokeDasharray="10 5"
            />
            <text x={x0 + chartW * 0.39} y={targetY - chartH * 0.13} fill={PALETTE.warning} fontSize={28} fontWeight={700}>
              默认 spring() 过冲 +16.3%
            </text>
          </g>
        )}

        {/* 正例曲线：校准阻尼 380 / 31，仅 1.5% 过冲 */}
        {frame >= cues.damped_compare && (
          <g>
            <polyline
              fill="none"
              stroke={PALETTE.mechanism}
              strokeWidth={6}
              strokeLinecap="round"
              points={goodPoints}
            />
            <text x={x0 + chartW * 0.56} y={targetY + 52} fill={PALETTE.mechanism} fontSize={28} fontWeight={700}>
              校准主力 380 / 31（过冲 1.5%）
            </text>
          </g>
        )}
      </svg>

      {/* 第三阶段结论标尺：贴合底线展开，不套白底卡片 */}
      {frame >= cues.decouple_opacity && (
        <div
          style={{
            marginTop: 8,
            paddingTop: 22,
            borderTop: `2px solid ${PALETTE.ink}`,
            display: "flex",
            justifyContent: "space-between",
            alignItems: "baseline",
            opacity: climaxOpacity,
            transform: `translateY(${(1 - climaxReveal) * 20}px)`,
          }}
        >
          <span style={{ fontSize: 34, fontWeight: 700, color: PALETTE.ink }}>
            位移允许轻过冲（380 / 31）
          </span>
          <span style={{ fontSize: 34, fontWeight: 700, color: PALETTE.mechanism }}>
            透明度与镜头坚持零过冲（200 / 29）
          </span>
        </div>
      )}
    </div>
  );
};

export const SampleScene: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  // 三层错峰进场：标签 0 帧 -> 主标题 +3 帧 -> 机制图 +6 帧
  const kickerOpacity = spring({ frame, fps, config: CRITICAL_SPRING });
  const titleMove = spring({ frame: Math.max(0, frame - 3), fps, config: MOVE_SPRING });
  const titleOpacity = spring({ frame: Math.max(0, frame - 3), fps, config: CRITICAL_SPRING });

  return (
    <AbsoluteFill
      style={{
        backgroundColor: PALETTE.bg,
        color: PALETTE.ink,
        padding: "76px 96px 150px",
        fontFamily: '"PingFang SC", "Noto Sans CJK SC", -apple-system, sans-serif',
      }}
    >
      <div
        style={{
          fontSize: 28,
          color: PALETTE.muted,
          letterSpacing: 3,
          opacity: kickerOpacity,
        }}
      >
        MOTION PHYSICS · DAMPING RATIO
      </div>

      <h1
        style={{
          margin: "18px 0 0",
          fontSize: 74,
          lineHeight: 1.15,
          fontWeight: 800,
          color: PALETTE.ink,
          opacity: titleOpacity,
          transform: `translateX(${(1 - titleMove) * 32}px)`,
        }}
      >
        为什么动效总像橡皮筋？
      </h1>

      <DampingMechanismChart />
      <SubtitleBar />
      <PaperGrainOverlay />
    </AbsoluteFill>
  );
};
