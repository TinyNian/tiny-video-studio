import { spring, useCurrentFrame, useVideoConfig } from "remotion";

export const SampleScene = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  // 拆轨解耦：位移用校准主力阻尼，透明度用临界阻尼零过冲
  const move = spring({ frame, fps, config: { mass: 1, stiffness: 380, damping: 31 } });
  const opacity = spring({ frame, fps, config: { mass: 1, stiffness: 200, damping: 29 } });

  return (
    <div style={{ opacity, transform: `translateY(${(1 - move) * 24}px)` }}>
      <h1>为什么动效总像橡皮筋？</h1>
    </div>
  );
};
