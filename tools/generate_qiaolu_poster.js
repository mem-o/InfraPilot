const fs = require("fs");
const path = require("path");

const root = path.resolve(__dirname, "..");
const outDir = path.join(root, "poster_output");
fs.mkdirSync(outDir, { recursive: true });

const W = 9450; // 80cm at 300dpi
const H = 10039; // 85cm at 300dpi
const cm = W / 80;

function esc(text) {
  return String(text)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function text(x, y, content, size, opts = {}) {
  const weight = opts.weight ? ` font-weight="${opts.weight}"` : "";
  const fill = opts.fill ? ` fill="${opts.fill}"` : "";
  const anchor = opts.anchor ? ` text-anchor="${opts.anchor}"` : "";
  const family = opts.family || "Microsoft YaHei, PingFang SC, Noto Sans CJK SC, Arial, sans-serif";
  const extra = opts.extra || "";
  return `<text x="${x}" y="${y}" font-family="${family}" font-size="${size}"${weight}${fill}${anchor}${extra}>${esc(content)}</text>`;
}

function line(x1, y1, x2, y2, color = "#D5DEE9", width = 8, extra = "") {
  return `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${color}" stroke-width="${width}" stroke-linecap="round" ${extra}/>`;
}

function rect(x, y, w, h, r = 24, fill = "#fff", stroke = "#D8E1EC", sw = 4, extra = "") {
  return `<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${r}" fill="${fill}" stroke="${stroke}" stroke-width="${sw}" ${extra}/>`;
}

function circle(cx, cy, r, fill, stroke = "none", sw = 0, extra = "") {
  return `<circle cx="${cx}" cy="${cy}" r="${r}" fill="${fill}" stroke="${stroke}" stroke-width="${sw}" ${extra}/>`;
}

function pathEl(d, fill = "none", stroke = "#0B3D91", sw = 8, extra = "") {
  return `<path d="${d}" fill="${fill}" stroke="${stroke}" stroke-width="${sw}" stroke-linecap="round" stroke-linejoin="round" ${extra}/>`;
}

function arrowMarker() {
  return `
  <marker id="arrowBlue" markerWidth="18" markerHeight="18" refX="14" refY="9" orient="auto">
    <path d="M2,2 L16,9 L2,16 Z" fill="#0B3D91"/>
  </marker>
  <marker id="arrowCyan" markerWidth="16" markerHeight="16" refX="13" refY="8" orient="auto">
    <path d="M2,2 L14,8 L2,14 Z" fill="#14B8C4"/>
  </marker>`;
}

function iconCamera(x, y, s = 1) {
  return `
    ${rect(x, y + 35 * s, 160 * s, 105 * s, 16 * s, "none", "#0B3D91", 8 * s)}
    ${rect(x + 32 * s, y + 12 * s, 58 * s, 32 * s, 8 * s, "none", "#0B3D91", 8 * s)}
    ${circle(x + 86 * s, y + 88 * s, 28 * s, "none", "#14B8C4", 8 * s)}
    ${line(x + 122 * s, y + 62 * s, x + 142 * s, y + 62 * s, "#14B8C4", 8 * s)}`;
}

function iconBridge(x, y, s = 1) {
  return `
    ${pathEl(`M${x} ${y + 138 * s} C${x + 45 * s} ${y + 42 * s}, ${x + 125 * s} ${y + 42 * s}, ${x + 170 * s} ${y + 138 * s}`, "none", "#0B3D91", 8 * s)}
    ${line(x + 10 * s, y + 138 * s, x + 180 * s, y + 138 * s, "#0B3D91", 8 * s)}
    ${line(x + 44 * s, y + 112 * s, x + 44 * s, y + 138 * s, "#14B8C4", 6 * s)}
    ${line(x + 88 * s, y + 88 * s, x + 88 * s, y + 138 * s, "#14B8C4", 6 * s)}
    ${line(x + 132 * s, y + 112 * s, x + 132 * s, y + 138 * s, "#14B8C4", 6 * s)}`;
}

function iconWave(x, y, s = 1) {
  return `
    ${pathEl(`M${x} ${y + 90 * s} C${x + 28 * s} ${y + 28 * s}, ${x + 52 * s} ${y + 152 * s}, ${x + 82 * s} ${y + 90 * s} S${x + 135 * s} ${y + 28 * s}, ${x + 166 * s} ${y + 90 * s}`, "none", "#0B3D91", 8 * s)}
    ${line(x, y + 150 * s, x + 170 * s, y + 150 * s, "#14B8C4", 7 * s)}
    ${circle(x + 84 * s, y + 150 * s, 14 * s, "#F59E0B")}`;
}

function iconReport(x, y, s = 1) {
  return `
    ${rect(x + 22 * s, y + 8 * s, 128 * s, 156 * s, 12 * s, "none", "#0B3D91", 8 * s)}
    ${line(x + 48 * s, y + 50 * s, x + 124 * s, y + 50 * s, "#14B8C4", 7 * s)}
    ${line(x + 48 * s, y + 84 * s, x + 124 * s, y + 84 * s, "#D5DEE9", 7 * s)}
    ${line(x + 48 * s, y + 118 * s, x + 100 * s, y + 118 * s, "#D5DEE9", 7 * s)}
    ${pathEl(`M${x + 112 * s} ${y + 124 * s} L${x + 132 * s} ${y + 144 * s} L${x + 166 * s} ${y + 94 * s}`, "none", "#F59E0B", 9 * s)}`;
}

function miniChart(x, y, w, h, color = "#14B8C4") {
  const pts = [
    [x, y + h * 0.78],
    [x + w * 0.14, y + h * 0.7],
    [x + w * 0.27, y + h * 0.56],
    [x + w * 0.38, y + h * 0.61],
    [x + w * 0.48, y + h * 0.22],
    [x + w * 0.58, y + h * 0.55],
    [x + w * 0.72, y + h * 0.44],
    [x + w * 0.86, y + h * 0.64],
    [x + w, y + h * 0.5],
  ];
  const d = pts.map((p, i) => `${i === 0 ? "M" : "L"}${p[0].toFixed(1)} ${p[1].toFixed(1)}`).join(" ");
  return `
    ${line(x, y + h, x + w, y + h, "#D5DEE9", 5)}
    ${line(x, y, x, y + h, "#D5DEE9", 5)}
    ${pathEl(d, "none", color, 10)}
    ${circle(x + w * 0.48, y + h * 0.22, 22, "#F59E0B", "#fff", 7)}`;
}

function dashboard(x, y, w, h) {
  const side = w * 0.32;
  return `
    ${rect(x, y, w, h, 34, "#FFFFFF", "#C8D6E6", 5)}
    ${rect(x, y, w, 145, 34, "#F3F6FA", "#C8D6E6", 0)}
    ${text(x + 70, y + 94, "平台驾驶舱", 58, { weight: 700, fill: "#0B3D91" })}
    ${circle(x + w - 210, y + 72, 23, "#14B8C4")}
    ${circle(x + w - 145, y + 72, 23, "#F59E0B")}
    ${circle(x + w - 80, y + 72, 23, "#D5DEE9")}
    ${rect(x + 70, y + 215, side - 105, h - 285, 22, "#F8FAFD", "#DDE6F0", 4)}
    ${text(x + 120, y + 300, "检测任务", 45, { weight: 700, fill: "#1F2937" })}
    ${["桥梁A-03", "道路K12+420", "索力点 S-07"].map((name, i) => `
      ${rect(x + 115, y + 365 + i * 155, side - 195, 96, 18, i === 1 ? "#FFF7ED" : "#FFFFFF", "#E2E8F0", 3)}
      ${circle(x + 160, y + 415 + i * 155, 18, i === 1 ? "#F59E0B" : "#14B8C4")}
      ${text(x + 205, y + 433 + i * 155, name, 35, { fill: "#1F2937" })}
    `).join("")}
    ${rect(x + side, y + 215, w * 0.36, h - 285, 22, "#FFFFFF", "#DDE6F0", 4)}
    ${text(x + side + 80, y + 300, "风险分布", 45, { weight: 700, fill: "#1F2937" })}
    ${pathEl(`M${x + side + 105} ${y + 730} C${x + side + 235} ${y + 420}, ${x + side + 470} ${y + 415}, ${x + side + 700} ${y + 680}`, "none", "#B8C7D9", 10)}
    ${pathEl(`M${x + side + 105} ${y + 790} C${x + side + 300} ${y + 570}, ${x + side + 470} ${y + 600}, ${x + side + 760} ${y + 430}`, "none", "#D6DFEA", 7)}
    ${circle(x + side + 270, y + 555, 28, "#14B8C4", "#fff", 8)}
    ${circle(x + side + 515, y + 610, 34, "#F59E0B", "#fff", 8)}
    ${circle(x + side + 675, y + 470, 24, "#1677FF", "#fff", 8)}
    ${rect(x + side + w * 0.38, y + 215, w * 0.25, h - 285, 22, "#F8FAFD", "#DDE6F0", 4)}
    ${text(x + side + w * 0.38 + 70, y + 300, "报告归档", 45, { weight: 700, fill: "#1F2937" })}
    ${miniChart(x + side + w * 0.38 + 80, y + 390, w * 0.18, 290, "#1677FF")}
    ${rect(x + side + w * 0.38 + 80, y + 755, w * 0.18, 76, 16, "#FFFFFF", "#DDE6F0", 3)}
    ${text(x + side + w * 0.38 + 120, y + 805, "自动生成检测记录", 34, { fill: "#1F2937" })}`;
}

function crackPanel(x, y, w, h) {
  return `
    ${rect(x, y, w, h, 28, "#F8FAFD", "#DDE6F0", 4)}
    ${text(x + 65, y + 88, "视觉识别链", 56, { weight: 700, fill: "#0B3D91" })}
    ${rect(x + 70, y + 135, w - 140, h - 215, 20, "#EBEFF5", "#D6DFEA", 3)}
    ${pathEl(`M${x + 160} ${y + 470} C${x + 300} ${y + 365}, ${x + 470} ${y + 570}, ${x + 650} ${y + 365} S${x + 950} ${y + 330}, ${x + 1120} ${y + 455}`, "none", "#9AA8B8", 12)}
    ${pathEl(`M${x + 300} ${y + 290} C${x + 430} ${y + 380}, ${x + 620} ${y + 240}, ${x + 780} ${y + 325}`, "none", "#B5C0CC", 9)}
    ${rect(x + w * 0.46, y + 250, 310, 165, 10, "none", "#F59E0B", 9)}
    ${rect(x + w * 0.58, y + 475, 230, 120, 10, "none", "#14B8C4", 8)}
    ${text(x + w * 0.46 + 18, y + 236, "裂缝 0.91", 33, { fill: "#F59E0B", weight: 700 })}
    ${text(x + 80, y + h - 50, "图像采集  →  病害框选  →  类型/位置输出", 39, { fill: "#1F2937" })}`;
}

function spectrumPanel(x, y, w, h) {
  return `
    ${rect(x, y, w, h, 28, "#FFFFFF", "#DDE6F0", 4)}
    ${text(x + 65, y + 88, "振动频谱链", 56, { weight: 700, fill: "#0B3D91" })}
    ${line(x + 95, y + h - 130, x + w - 90, y + h - 130, "#D5DEE9", 6)}
    ${line(x + 95, y + 145, x + 95, y + h - 130, "#D5DEE9", 6)}
    ${miniChart(x + 115, y + 200, w - 245, h - 410, "#14B8C4")}
    ${text(x + w - 335, y + 258, "异常峰值", 34, { fill: "#F59E0B", weight: 700 })}
    ${text(x + 80, y + h - 50, "振动采集  →  频谱分析  →  结构异常判断", 39, { fill: "#1F2937" })}`;
}

function metric(x, y, label, value, note) {
  return `
    ${rect(x, y, 1180, 360, 28, "#FFFFFF", "#DDE6F0", 4)}
    ${text(x + 72, y + 132, value, 92, { weight: 800, fill: "#0B3D91" })}
    ${text(x + 72, y + 220, label, 42, { weight: 700, fill: "#1F2937" })}
    ${text(x + 72, y + 286, note, 31, { fill: "#667085" })}`;
}

const flowNodes = [
  ["多源感知", "图像 / 振动 / 现场巡检"],
  ["智能识别", "裂缝、坑槽、构件异常"],
  ["风险评估", "频谱特征与病害等级"],
  ["工单处置", "记录、报告、任务流转"],
  ["复检归档", "形成可追溯养护依据"],
];

const flowX = [840, 2560, 4280, 6000, 7720];
const flowY = 3090;

const svg = `<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="80cm" height="85cm" viewBox="0 0 ${W} ${H}" role="img" aria-label="桥路慧检项目展板白色内容区">
<defs>
  ${arrowMarker()}
  <style>
    .small { letter-spacing: 0; }
  </style>
  <linearGradient id="headerLine" x1="0" y1="0" x2="1" y2="0">
    <stop offset="0" stop-color="#0B3D91"/>
    <stop offset="0.72" stop-color="#1677FF"/>
    <stop offset="1" stop-color="#14B8C4"/>
  </linearGradient>
</defs>

${rect(0, 0, W, H, 0, "#FFFFFF", "none", 0)}
${rect(472, 470, 8506, 145, 72, "#F3F6FA", "none", 0)}
${rect(472, 470, 2280, 145, 72, "#0B3D91", "none", 0)}
${text(560, 1480, "桥路慧检", 460, { weight: 800, fill: "#0B3D91" })}
${text(575, 1855, "面向桥梁与道路病害的多源智能检测闭环系统", 185, { weight: 500, fill: "#1F2937" })}
${line(575, 2028, 8885, 2028, "url(#headerLine)", 20)}

${text(7185, 965, "广州大学", 120, { weight: 800, fill: "#0B3D91" })}
${text(7185, 1160, "指导老师：叶茂", 66, { fill: "#1F2937" })}
${text(7185, 1318, "团队成员：罗欢、陈晋艺、贾竞尧、谢卓群", 50, { fill: "#344054" })}
${text(7185, 1448, "黄冠华、周子懿、杨睿一", 50, { fill: "#344054" })}

${text(575, 2415, "检测闭环", 92, { weight: 800, fill: "#0B3D91" })}
${text(1050, 2415, "从现场采集到复检归档，形成可追溯的土木设施检测流程", 60, { fill: "#667085" })}
${line(910, flowY, 8540, flowY, "#0B3D91", 14, 'marker-end="url(#arrowBlue)"')}
${flowNodes.map(([title, sub], i) => `
  ${circle(flowX[i], flowY, 145, "#FFFFFF", "#0B3D91", 10)}
  ${circle(flowX[i], flowY, 82, i === 2 ? "#F59E0B" : "#14B8C4")}
  ${text(flowX[i], flowY + 250, title, 67, { weight: 800, fill: "#0B3D91", anchor: "middle" })}
  ${text(flowX[i], flowY + 345, sub, 39, { fill: "#667085", anchor: "middle" })}
`).join("")}

${rect(575, 3820, 2100, 1545, 34, "#F8FAFD", "#DDE6F0", 4)}
${text(700, 3978, "多源感知", 72, { weight: 800, fill: "#0B3D91" })}
${text(700, 4078, "覆盖桥梁、道路与索力检测场景", 42, { fill: "#667085" })}
${iconCamera(790, 4280, 1.15)}
${text(1050, 4395, "道路图像", 50, { weight: 700, fill: "#1F2937" })}
${text(1050, 4475, "坑槽、裂缝、剥落识别", 36, { fill: "#667085" })}
${iconBridge(790, 4695, 1.15)}
${text(1050, 4810, "桥梁结构", 50, { weight: 700, fill: "#1F2937" })}
${text(1050, 4890, "构件病害与巡检记录", 36, { fill: "#667085" })}
${iconWave(790, 5115, 1.15)}
${text(1050, 5230, "振动传感", 50, { weight: 700, fill: "#1F2937" })}
${text(1050, 5310, "频谱峰值与索力状态", 36, { fill: "#667085" })}

${crackPanel(2895, 3820, 2795, 1545)}
${spectrumPanel(2895, 5545, 2795, 1370)}
${dashboard(5950, 3820, 2940, 3095)}

${rect(575, 7255, 2650, 1260, 34, "#F8FAFD", "#DDE6F0", 4)}
${text(700, 7425, "平台闭环小结", 70, { weight: 800, fill: "#0B3D91" })}
${text(700, 7570, "桥路慧检面向桥梁、道路与索力检测场景，", 46, { fill: "#1F2937" })}
${text(700, 7650, "融合视觉识别与振动频谱分析，支持病害", 46, { fill: "#1F2937" })}
${text(700, 7730, "识别、索力评估、结果管理和辅助决策。", 46, { fill: "#1F2937" })}
${text(700, 7895, "检测", 52, { weight: 800, fill: "#0B3D91" })}
${line(875, 7878, 1265, 7878, "#14B8C4", 8, 'marker-end="url(#arrowCyan)"')}
${text(1315, 7895, "分析", 52, { weight: 800, fill: "#0B3D91" })}
${line(1490, 7878, 1880, 7878, "#14B8C4", 8, 'marker-end="url(#arrowCyan)"')}
${text(1930, 7895, "存储", 52, { weight: 800, fill: "#0B3D91" })}
${line(2105, 7878, 2495, 7878, "#14B8C4", 8, 'marker-end="url(#arrowCyan)"')}
${text(2545, 7895, "应用", 52, { weight: 800, fill: "#0B3D91" })}

${rect(3425, 7255, 2650, 1260, 34, "#FFFFFF", "#DDE6F0", 4)}
${text(3550, 7425, "关键指标", 70, { weight: 800, fill: "#0B3D91" })}
${metric(3570, 7555, "病害识别", "≥ 90%", "示意指标，后续替换真实测试结果")}
${metric(4845, 7555, "报告生成", "自动", "巡检记录、风险等级、处置建议")}
${metric(3570, 7975, "频谱分析", "峰值", "提取固有频率与异常响应")}
${metric(4845, 7975, "多场景", "3 类", "桥梁 / 道路 / 索力检测")}

${rect(6275, 7255, 2615, 1260, 34, "#F8FAFD", "#DDE6F0", 4)}
${text(6400, 7425, "应用价值", 70, { weight: 800, fill: "#0B3D91" })}
${["安全|提前发现结构与路面异常", "效率|降低人工巡检与记录成本", "决策|形成可追溯的养护依据"].map((item, i) => {
  const [head, body] = item.split("|");
  const y = 7600 + i * 245;
  return `
    ${circle(6465, y - 18, 40, i === 0 ? "#F59E0B" : "#14B8C4")}
    ${text(6535, y, head, 58, { weight: 800, fill: "#0B3D91" })}
    ${text(6815, y, body, 44, { fill: "#1F2937" })}
  `;
}).join("")}

${line(575, 8970, 8885, 8970, "#DDE6F0", 6)}
${text(575, 9165, "作品名称：桥路慧检——基于视觉识别与振动频谱分析的土木设施智能检测平台", 48, { fill: "#344054" })}
${text(575, 9295, "所在学校：广州大学", 48, { fill: "#344054" })}
${text(2210, 9295, "团队成员：罗欢、陈晋艺、贾竞尧、谢卓群、黄冠华、周子懿、杨睿一", 48, { fill: "#344054" })}
${text(7420, 9295, "指导老师：叶茂", 48, { fill: "#344054" })}

${text(575, 9758, "注：本版为示意图版，可将驾驶舱、病害识别、频谱曲线替换为真实项目截图。", 35, { fill: "#98A2B3" })}
</svg>
`;

const svgPath = path.join(outDir, "qiaolu_huijian_80x85cm.svg");
const htmlPath = path.join(outDir, "qiaolu_huijian_80x85cm_preview.html");

fs.writeFileSync(svgPath, svg, "utf8");
fs.writeFileSync(
  htmlPath,
  `<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<title>桥路慧检 80×85cm 展板内容区</title>
<style>
  body { margin: 0; background: #e5e7eb; }
  .wrap { width: min(100vw, 1100px); margin: 0 auto; padding: 24px; box-sizing: border-box; }
  img { width: 100%; height: auto; display: block; background: white; box-shadow: 0 12px 40px rgba(15, 23, 42, .16); }
</style>
<div class="wrap">
  <img src="./qiaolu_huijian_80x85cm.svg" alt="桥路慧检 80×85cm 展板内容区">
</div>
</html>
`,
  "utf8"
);

console.log(JSON.stringify({ svgPath, htmlPath, width: W, height: H }, null, 2));
