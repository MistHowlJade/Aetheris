// CSS/SVG 绘制的 Minecraft 像素风景：方太阳、方块云、阶梯山丘、草方块地层。
// 颜色全部走 CSS 变量，深浅主题自动切换（清晨 / 夜晚）。

function stepped(points: [number, number][], width: number, height: number) {
  // 把折线点转成阶梯状多边形（像素块边缘）
  let d = `M0 ${height} L0 ${points[0][1]}`;
  for (let i = 1; i < points.length; i++) {
    d += ` L${points[i][0]} ${points[i - 1][1]} L${points[i][0]} ${points[i][1]}`;
  }
  d += ` L${width} ${points[points.length - 1][1]} L${width} ${height} Z`;
  return d;
}

const W = 1440;
const H = 900;

const farHill = stepped(
  [
    [0, 560], [180, 520], [360, 560], [540, 480], [720, 540],
    [900, 500], [1080, 560], [1260, 510], [1440, 550],
  ],
  W, H,
);
const midHill = stepped(
  [
    [0, 660], [240, 610], [480, 660], [720, 590], [960, 650],
    [1200, 605], [1440, 655],
  ],
  W, H,
);
const nearGround = stepped(
  [
    [0, 780], [300, 745], [620, 780], [940, 740], [1220, 775], [1440, 750],
  ],
  W, H,
);

// 方块云：一组矩形拼成的像素云
function Cloud({ x, y, scale = 1 }: { x: number; y: number; scale?: number }) {
  const u = 18 * scale;
  const blocks: [number, number, number][] = [
    [0, 1, 6], [1, 0, 3], [4, 0, 2], [0, 2, 5],
  ];
  return (
    <g fill="var(--cloud)">
      {blocks.map(([bx, by, len], i) => (
        <rect key={i} x={x + bx * u} y={y + by * u} width={len * u} height={u} />
      ))}
    </g>
  );
}

// 像素树：树干 + 方块树冠
function Tree({ x, y, scale = 1 }: { x: number; y: number; scale?: number }) {
  const u = 14 * scale;
  return (
    <g>
      <rect x={x + 2 * u} y={y - 3 * u} width={u} height={3 * u} fill="var(--dirt-dark)" />
      <rect x={x} y={y - 6 * u} width={5 * u} height={3 * u} fill="var(--hill-near)" />
      <rect x={x + u} y={y - 7 * u} width={3 * u} height={u} fill="var(--hill-mid)" />
    </g>
  );
}

const STARS: [number, number, number][] = [
  [90, 70, 3], [240, 140, 2], [420, 60, 3], [610, 120, 2], [760, 50, 3],
  [930, 150, 2], [1080, 80, 3], [1240, 170, 2], [1360, 60, 3], [520, 200, 2],
  [160, 260, 2], [1180, 260, 2], [860, 230, 2], [340, 300, 2],
];

export default function Background() {
  return (
    <div className="fixed inset-0 -z-10 overflow-hidden" aria-hidden="true">
      <svg
        className="h-full w-full"
        viewBox={`0 0 ${W} ${H}`}
        preserveAspectRatio="xMidYMax slice"
      >
        <defs>
          <linearGradient id="sky" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="var(--sky-top)" />
            <stop offset="55%" stopColor="var(--sky-mid)" />
            <stop offset="100%" stopColor="var(--sky-low)" />
          </linearGradient>
        </defs>
        <rect width={W} height={H} fill="url(#sky)" />

        {/* 星星只在深色主题可见 */}
        <g fill="#ffffff" className="opacity-0 dark:opacity-80">
          {STARS.map(([x, y, size], i) => (
            <rect key={i} x={x} y={y} width={size} height={size} />
          ))}
        </g>

        {/* 方太阳 / 方月亮 */}
        <rect x={1350} y={64} width={64} height={64} fill="var(--sun)" opacity={0.95} />
        <rect x={1338} y={52} width={88} height={88} fill="var(--sun)" opacity={0.14} />

        <Cloud x={120} y={120} />
        <Cloud x={560} y={80} scale={0.8} />
        <Cloud x={880} y={190} scale={1.15} />
        <Cloud x={300} y={250} scale={0.65} />

        <path d={farHill} fill="var(--hill-far)" opacity={0.75} />
        <path d={midHill} fill="var(--hill-mid)" opacity={0.9} />
        {/* 草地像素斑点 */}
        <g fill="var(--hill-near)" opacity={0.45}>
          {[120, 420, 700, 1010, 1290].map((x) => (
            <rect key={x} x={x} y={668} width={30} height={12} />
          ))}
          {[270, 560, 860, 1150].map((x) => (
            <rect key={x} x={x} y={700} width={24} height={10} />
          ))}
        </g>

        {/* 湖面 */}
        <rect x={980} y={700} width={460} height={46} fill="var(--water)" opacity={0.55} />
        <rect x={1040} y={714} width={120} height={6} fill="#ffffff" opacity={0.25} />
        <rect x={1200} y={728} width={80} height={6} fill="#ffffff" opacity={0.2} />

        <Tree x={150} y={700} />
        <Tree x={330} y={725} scale={0.8} />
        <Tree x={760} y={705} scale={1.1} />

        {/* 近景草方块地层 */}
        <path d={nearGround} fill="var(--hill-near)" />
        <rect x={0} y={812} width={W} height={H - 812} fill="var(--dirt)" />
        <rect x={0} y={812} width={W} height={10} fill="var(--hill-near)" />
        {/* 泥土像素斑点 */}
        <g fill="var(--dirt-dark)" opacity={0.7}>
          {[60, 260, 470, 690, 900, 1120, 1330].map((x) => (
            <rect key={x} x={x} y={845} width={26} height={14} />
          ))}
          {[160, 380, 590, 800, 1010, 1230].map((x) => (
            <rect key={x} x={x} y={872} width={20} height={12} />
          ))}
        </g>
      </svg>
      {/* 轻微暗角，让玻璃面板更稳 */}
      <div
        className="absolute inset-0"
        style={{
          background:
            'radial-gradient(120% 90% at 50% 40%, transparent 55%, rgba(10,16,26,0.16) 100%)',
        }}
      />
    </div>
  );
}
