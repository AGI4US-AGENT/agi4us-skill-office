// made68-status-light — 项目介绍 deck (PptxGenJS)
// Run: node build_deck.js
// Design system adapted from the "biotech_cloud_rd_infrastructure_proposal" template
// (deep navy + teal accents, 16:9); content rewritten for this project.

const pptxgen = require("pptxgenjs");

// ── Palette (product colors match the actual keyboard lighting) ──────────
const BG_NAVY     = "0F1E35";
const TEAL        = "2EE5BA";
const WHITE       = "FFFFFF";
const TEXT_MUTED  = "94A3B8";
const TEXT_DIMMER = "64748B";
const ROW_ALT     = "1A2B45";
const ROW_HEADER  = "14243E";
const RUN_CYAN    = "00D8FF";   // running 青呼吸
const WAIT_AMBER  = "FFC800";   // waiting 黄闪
const DONE_GREEN  = "00FF5A";   // done / idle 绿
const ERR_RED     = "FF2222";   // error 红
const FONT        = "Microsoft YaHei";
const MONO        = "Consolas";

function addFooter(slide, pageNum) {
  slide.addText(
    [
      { text: "made68-status-light", options: { color: TEXT_DIMMER } },
      { text: "  |  ", options: { color: TEXT_DIMMER } },
      { text: "开源项目介绍 · 2026-10", options: { color: TEXT_DIMMER } },
    ],
    { x: 0.4, y: 5.32, w: 6.5, h: 0.25, fontSize: 9, fontFace: FONT, margin: 0 }
  );
  if (pageNum) {
    slide.addText(String(pageNum), {
      x: 9.4, y: 5.32, w: 0.3, h: 0.25,
      fontSize: 9, fontFace: FONT, color: TEXT_DIMMER, align: "right", margin: 0,
    });
  }
}

function addEyebrowAndTitle(slide, eyebrow, title, opts = {}) {
  const titleY = opts.titleY ?? 0.55;
  const titleH = opts.titleH ?? 0.8;
  const titleW = opts.titleW ?? 9.2;
  slide.addText(eyebrow, {
    x: 0.4, y: 0.2, w: 9, h: 0.3,
    fontSize: 11, fontFace: FONT, bold: true,
    color: TEAL, charSpacing: 5, margin: 0,
  });
  slide.addText(title, {
    x: 0.4, y: titleY, w: titleW, h: titleH,
    fontSize: 26, fontFace: FONT, bold: true,
    color: WHITE, margin: 0,
  });
}

async function build() {
  const pres = new pptxgen();
  pres.layout = "LAYOUT_16x9";
  pres.title = "MADE68 键盘状态灯 — Agent 任务状态可视化";
  pres.author = "made68-status-light";

  // ══════════════════════════ 1 封面 ══════════════════════════
  {
    const s = pres.addSlide();
    s.background = { color: BG_NAVY };
    s.addShape(pres.shapes.RECTANGLE, {
      x: 0, y: 0, w: 10, h: 0.12, fill: { color: TEAL }, line: { type: "none" },
    });
    s.addText("开源项目介绍 · 内部技术分享", {
      x: 0.5, y: 1.35, w: 9, h: 0.35,
      fontSize: 13, fontFace: FONT, bold: true,
      color: TEAL, charSpacing: 6, align: "center", margin: 0,
    });
    s.addText(
      [
        { text: "MADE68 键盘状态灯", options: { breakLine: true } },
        { text: "让 AI 编程 Agent 的任务状态\n“长”在键盘上" },
      ],
      { x: 0.5, y: 1.75, w: 9, h: 2.0, fontSize: 36, fontFace: FONT, bold: true,
        color: WHITE, align: "center", margin: 0 }
    );
    s.addShape(pres.shapes.LINE, {
      x: 4.25, y: 3.85, w: 1.5, h: 0, line: { color: TEAL, width: 2 },
    });
    s.addText("一块已有 RGB 灯的磁轴键盘 + 一条 raw HID 通道 = 常亮在视野边缘的状态指示", {
      x: 0.7, y: 4.0, w: 8.6, h: 0.4,
      fontSize: 13, fontFace: FONT, color: TEXT_MUTED, align: "center", margin: 0,
    });
    s.addText("2026 年 10 月", {
      x: 0.5, y: 4.45, w: 9, h: 0.3,
      fontSize: 11, fontFace: FONT, color: TEXT_MUTED, align: "center", margin: 0,
    });
    addFooter(s, null);
    s.addNotes(
      "开场：这是一个很小的开源项目——把键盘 RGB 变成 AI 编程工具的状态灯。" +
      "不需要新硬件，复用的是已经摆在桌上的磁轴键盘。" +
      "重点讲三件事：为什么做、怎么做到的、现在能用到什么程度。"
    );
  }

  // ══════════════════════════ 2 概览 ══════════════════════════
  {
    const s = pres.addSlide();
    s.background = { color: BG_NAVY };
    addEyebrowAndTitle(s, "项目概览", "一块键盘，三个 Agent，零额外硬件", { titleH: 0.7 });

    const stats = [
      { label: "灯位", big: "285", sub: "键位区 + 前缘 + 两侧板\n逐颗可编程" },
      { label: "工具", big: "3", sub: "Grok · Claude Code · Codex\n一套状态判定通吃" },
      { label: "硬件成本", big: "0", sub: "复用已有 MADE68 PRO\n不新增任何设备" },
    ];
    const colW = 3.0, startX = 0.5;
    stats.forEach((st, i) => {
      const x = startX + i * colW;
      s.addText(st.label, {
        x, y: 1.55, w: colW, h: 0.3, fontSize: 11, fontFace: FONT, bold: true,
        color: TEAL, charSpacing: 5, align: "center", margin: 0,
      });
      s.addText(st.big, {
        x, y: 1.9, w: colW, h: 0.85, fontSize: 52, fontFace: FONT, bold: true,
        color: WHITE, align: "center", margin: 0,
      });
      s.addText(st.sub, {
        x, y: 2.8, w: colW, h: 0.75, fontSize: 11, fontFace: FONT,
        color: TEXT_MUTED, align: "center", margin: 0,
      });
    });

    s.addText("项目定位", {
      x: 0.4, y: 3.75, w: 9, h: 0.3, fontSize: 11, fontFace: FONT, bold: true,
      color: TEAL, charSpacing: 5, margin: 0,
    });
    s.addText(
      [
        { text: "读取三个编程 Agent 的会话日志（只读，不改任何文件），把“在跑 / 等你确认 / 完成 / 空闲”映射成键盘灯效", options: { bullet: true, breakLine: true } },
        { text: "免驱直连：不动固件、不装内核驱动，raw HID 直接写帧；退出后键盘自动恢复用户自己的灯效", options: { bullet: true, breakLine: true } },
        { text: "插件化分发：一个 SessionStart hook 自动拉起，三个工具共用单实例", options: { bullet: true } },
      ],
      { x: 0.45, y: 4.08, w: 9.1, h: 1.15, fontSize: 11.5, fontFace: FONT,
        color: WHITE, paraSpaceAfter: 4, margin: 0 }
    );
    addFooter(s, 2);
    s.addNotes(
      "记住三个数字：285 个灯位、3 个工具、0 硬件成本。" +
      "项目的定位是“状态可视化层”——不碰 Agent 本体，只读日志、只写灯。"
    );
  }

  // ══════════════════════════ 3 痛点 ══════════════════════════
  {
    const s = pres.addSlide();
    s.background = { color: BG_NAVY };
    addEyebrowAndTitle(s, "为什么做这个", "多开 Agent 时，最大的成本是“切换窗口确认”", { titleH: 0.7 });

    const items = [
      { t: "看不见", d: "任务在后台跑，进度只存在于另一个窗口里" },
      { t: "不知道谁在等", d: "三个工具同时跑，无法一眼分清哪个需要你确认" },
      { t: "打断心流", d: "每隔几分钟切一次窗口，注意力被反复打断" },
    ];
    items.forEach((it, i) => {
      const x = 0.4 + i * 3.05;
      s.addShape(pres.shapes.RECTANGLE, {
        x, y: 1.5, w: 2.85, h: 1.5, fill: { color: ROW_ALT }, line: { type: "none" },
      });
      s.addShape(pres.shapes.RECTANGLE, {
        x, y: 1.5, w: 0.05, h: 1.5, fill: { color: TEAL }, line: { type: "none" },
      });
      s.addText(it.t, {
        x: x + 0.2, y: 1.65, w: 2.5, h: 0.4, fontSize: 17, fontFace: FONT, bold: true,
        color: WHITE, margin: 0,
      });
      s.addText(it.d, {
        x: x + 0.2, y: 2.08, w: 2.5, h: 0.85, fontSize: 10.5, fontFace: FONT,
        color: TEXT_MUTED, margin: 0,
      });
    });

    s.addText("问题的本质", {
      x: 0.4, y: 3.35, w: 9, h: 0.3, fontSize: 11, fontFace: FONT, bold: true,
      color: TEAL, charSpacing: 5, margin: 0,
    });
    s.addText(
      "Agent 的状态信息始终“不在视野边缘”——要么盯着屏幕看，要么切窗口问。\n键盘是双手始终在碰的设备，它的 RGB 灯恰好是一个天然的、常亮在视野边缘的输出面。",
      { x: 0.45, y: 3.68, w: 9.1, h: 0.95, fontSize: 13, fontFace: FONT,
        color: WHITE, lineSpacingMultiple: 1.2, margin: 0 }
    );

    s.addShape(pres.shapes.RECTANGLE, {
      x: 0.4, y: 4.85, w: 9.2, h: 0.35, fill: { color: ROW_ALT }, line: { type: "none" },
    });
    s.addText(
      [
        { text: "一句话：", options: { color: TEAL, bold: true } },
        { text: "不用新增屏幕、不用新增设备——把“状态”搬到已经亮着的灯上。", options: { color: WHITE } },
      ],
      { x: 0.55, y: 4.88, w: 8.9, h: 0.3, fontSize: 12, fontFace: FONT, margin: 0 }
    );
    addFooter(s, 3);
    s.addNotes(
      "讲痛点时不用展开技术细节：核心是“状态信息不在视野边缘”。" +
      "键盘灯是现成的显示面：285 颗灯就在手指下面，而且不额外占用视觉资源。"
    );
  }

  // ══════════════════════════ 4 方案 ══════════════════════════
  {
    const s = pres.addSlide();
    s.background = { color: BG_NAVY };
    addEyebrowAndTitle(s, "解法", "把键盘 RGB 变成状态显示屏", { titleH: 0.7 });

    const steps = [
      { n: "01", t: "读", d: "只读三个 Agent 的会话日志\n识别“在跑 / 等确认 / 完成”" },
      { n: "02", t: "判", d: "三工具状态聚合\n按优先级取最需要关注的那个" },
      { n: "03", t: "写", d: "raw HID 直写 285 个灯位\n5Hz 刷新保持颜色" },
    ];
    steps.forEach((st, i) => {
      const x = 0.5 + i * 3.1;
      s.addShape(pres.shapes.OVAL, {
        x: x + 0.1, y: 1.55, w: 0.62, h: 0.62, fill: { color: TEAL }, line: { type: "none" },
      });
      s.addText(st.n, {
        x: x + 0.1, y: 1.55, w: 0.62, h: 0.62, fontSize: 15, fontFace: FONT, bold: true,
        color: BG_NAVY, align: "center", valign: "middle", margin: 0,
      });
      s.addText(st.t, {
        x: x + 0.85, y: 1.6, w: 2.0, h: 0.55, fontSize: 20, fontFace: FONT, bold: true,
        color: WHITE, valign: "middle", margin: 0,
      });
      s.addText(st.d, {
        x: x + 0.1, y: 2.35, w: 2.7, h: 0.95, fontSize: 10.5, fontFace: FONT,
        color: TEXT_MUTED, margin: 0,
      });
      if (i < 2) {
        s.addText("→", {
          x: x + 2.55, y: 1.62, w: 0.5, h: 0.5, fontSize: 20, fontFace: FONT,
          color: TEAL, align: "center", margin: 0,
        });
      }
    });

    s.addText("为什么可行", {
      x: 0.4, y: 3.5, w: 9, h: 0.3, fontSize: 11, fontFace: FONT, bold: true,
      color: TEAL, charSpacing: 5, margin: 0,
    });
    s.addText(
      [
        { text: "键盘是标准 USB HID 设备，自带一个厂商自定义接口（usage_page 0xFF60 / usage 0x61），免驱可写", options: { bullet: true, breakLine: true } },
        { text: "RGB 灯效由固件实时渲染，写入的帧是“暂态”的——不发就自动回退，天然免恢复", options: { bullet: true, breakLine: true } },
        { text: "三个 Agent 的会话日志都是结构化文本，状态判定成熟（小屏项目已跑通同款逻辑）", options: { bullet: true } },
      ],
      { x: 0.45, y: 3.83, w: 9.1, h: 1.35, fontSize: 11.5, fontFace: FONT,
        color: WHITE, paraSpaceAfter: 4, margin: 0 }
    );
    addFooter(s, 4);
    s.addNotes(
      "三步：读日志 → 判状态 → 写灯。可行性来自三个现成条件：" +
      "键盘有免驱的厂商接口、RGB 帧天然是暂态的、日志是结构化的。"
    );
  }

  // ══════════════════════════ 5 状态灯效表 ══════════════════════════
  {
    const s = pres.addSlide();
    s.background = { color: BG_NAVY };
    addEyebrowAndTitle(s, "效果", "六种状态，一眼识别", { titleH: 0.7 });

    const rows = [
      { c: RUN_CYAN,   st: "运行中",   trig: "任一 Agent 正在推理 / 执行工具",   eff: "青色呼吸（2.4 秒周期）" },
      { c: WAIT_AMBER, st: "等你确认", trig: "计划审批、命令批准",                 eff: "黄色闪烁（1Hz）" },
      { c: DONE_GREEN, st: "一轮完成", trig: "运行 → 空闲的过渡",                  eff: "绿色闪烁 10 秒，转常亮" },
      { c: DONE_GREEN, st: "空闲",     trig: "会话还开着，都没在跑",               eff: "绿色常亮" },
      { c: ERR_RED,    st: "出错",     trig: "hook 下发（错误事件）",              eff: "红色闪烁" },
      { c: TEXT_MUTED, st: "全部离线", trig: "三个工具都没有活跃会话",             eff: "停止发包，2-3 秒回到 Hive 原配色" },
    ];

    // header
    const hx = 0.4, hy = 1.42, colW = [2.05, 2.75, 3.3, 1.1];
    const cx = [hx, hx + colW[0], hx + colW[0] + colW[1], hx + colW[0] + colW[1] + colW[2]];
    s.addText("状态", { x: cx[0] + 0.15, y: hy, w: colW[0], h: 0.3, fontSize: 10, fontFace: FONT,
      bold: true, color: TEXT_DIMMER, charSpacing: 4, margin: 0 });
    s.addText("触发条件", { x: cx[1] + 0.15, y: hy, w: colW[1], h: 0.3, fontSize: 10, fontFace: FONT,
      bold: true, color: TEXT_DIMMER, charSpacing: 4, margin: 0 });
    s.addText("灯效", { x: cx[2] + 0.15, y: hy, w: colW[2], h: 0.3, fontSize: 10, fontFace: FONT,
      bold: true, color: TEXT_DIMMER, charSpacing: 4, margin: 0 });

    const rowH = 0.5, top = 1.75;
    rows.forEach((r, i) => {
      const y = top + i * rowH;
      const fill = i % 2 === 0 ? ROW_ALT : "152642";
      for (let c = 0; c < 4; c++) {
        s.addShape(pres.shapes.RECTANGLE, {
          x: cx[c], y, w: colW[c], h: rowH, fill: { color: fill }, line: { type: "none" },
        });
      }
      // color swatch
      s.addShape(pres.shapes.OVAL, {
        x: cx[0] + 0.12, y: y + 0.14, w: 0.22, h: 0.22,
        fill: { color: r.c }, line: { type: "none" },
      });
      s.addText(r.st, { x: cx[0] + 0.42, y, w: colW[0] - 0.5, h: rowH, fontSize: 12.5,
        fontFace: FONT, bold: true, color: WHITE, valign: "middle", margin: 0 });
      s.addText(r.trig, { x: cx[1] + 0.15, y, w: colW[1] - 0.2, h: rowH, fontSize: 10.5,
        fontFace: FONT, color: TEXT_MUTED, valign: "middle", margin: 0 });
      s.addText(r.eff, { x: cx[2] + 0.15, y, w: colW[2] - 0.2, h: rowH, fontSize: 10.5,
        fontFace: FONT, color: WHITE, valign: "middle", margin: 0 });
      const hex = r.c === RUN_CYAN ? "#00D8FF" : r.c === WAIT_AMBER ? "#FFC800"
        : r.c === DONE_GREEN ? "#00FF5A" : r.c === ERR_RED ? "#FF2222" : "—";
      s.addText(hex, { x: cx[3] + 0.15, y, w: colW[3] - 0.2, h: rowH, fontSize: 10,
        fontFace: MONO, color: TEXT_MUTED, valign: "middle", margin: 0 });
    });

    s.addText(
      [
        { text: "多工具同时活跃时按优先级取最高：", options: { color: TEXT_MUTED } },
        { text: "等你确认 > 运行中 > 空闲 > 离线", options: { color: TEAL, bold: true } },
        { text: "；hook 下发的状态优先于一切。", options: { color: TEXT_MUTED } },
      ],
      { x: 0.4, y: 4.85, w: 9.2, h: 0.35, fontSize: 10.5, fontFace: FONT, margin: 0 }
    );
    addFooter(s, 5);
    s.addNotes(
      "这页是项目最直观的成果：六种状态六种灯效。" +
      "特别说明两点：绿闪 10 秒转常亮是“完成感”；离线状态直接停发，键盘自动回到用户自己 Hive 里保存的灯效——不覆盖用户的个性化配置。"
    );
  }

  // ══════════════════════════ 6 技术原理 ══════════════════════════
  {
    const s = pres.addSlide();
    s.background = { color: BG_NAVY };
    addEyebrowAndTitle(s, "技术原理", "65 字节报文，绕过厂商驱动的直连通道", { titleH: 0.7 });

    // Left: protocol spec block
    s.addText("报文结构", {
      x: 0.4, y: 1.42, w: 4.4, h: 0.3, fontSize: 11, fontFace: FONT, bold: true,
      color: TEAL, charSpacing: 5, margin: 0,
    });
    s.addShape(pres.shapes.RECTANGLE, {
      x: 0.4, y: 1.72, w: 4.45, h: 2.5, fill: { color: "0B1829" }, line: { type: "none" },
    });
    s.addText(
      [
        { text: "65 字节 raw HID 报文\n", options: { color: TEXT_MUTED, bold: true } },
        { text: "[0]     0x00   report id\n[1]     0x07|0x0F   prefix\n[2]     command  0x86 帧数据\n[3]     payload 长度\n[7:9]   CRC16-CCITT-FALSE\n[9:]    start + RGB×17\n", options: { color: TEAL } },
        { text: "\n285 灯位：键位区 0-254\n前缘 255-258 · 侧板 259-284\n每帧 ≈ 1.3KB · 5Hz 刷新", options: { color: TEXT_MUTED } },
      ],
      { x: 0.55, y: 1.85, w: 4.2, h: 2.25, fontSize: 9.5, fontFace: MONO,
        lineSpacingMultiple: 1.15, margin: 0 }
    );

    // Right: transient frame diagram
    s.addText("帧是“暂态”的", {
      x: 5.15, y: 1.42, w: 4.4, h: 0.3, fontSize: 11, fontFace: FONT, bold: true,
      color: TEAL, charSpacing: 5, margin: 0,
    });
    const boxY = 1.85;
    const boxes = [
      { x: 5.15, w: 1.55, t: "状态监视器" },
      { x: 6.95, w: 1.15, t: "HID 帧" },
      { x: 8.35, w: 1.2, t: "键盘固件" },
    ];
    boxes.forEach((b) => {
      s.addShape(pres.shapes.RECTANGLE, {
        x: b.x, y: boxY, w: b.w, h: 0.55, fill: { color: ROW_ALT }, line: { type: "none" },
      });
      s.addText(b.t, {
        x: b.x, y: boxY, w: b.w, h: 0.55, fontSize: 10, fontFace: FONT, bold: true,
        color: WHITE, align: "center", valign: "middle", margin: 0,
      });
    });
    s.addText("→", { x: 6.72, y: boxY - 0.02, w: 0.22, h: 0.55, fontSize: 16, fontFace: FONT,
      color: TEAL, align: "center", valign: "middle", margin: 0 });
    s.addText("→", { x: 8.12, y: boxY - 0.02, w: 0.22, h: 0.55, fontSize: 16, fontFace: FONT,
      color: TEAL, align: "center", valign: "middle", margin: 0 });

    s.addText(
      "持续刷新 → 颜色保持\n停止发送 2-3 秒 → 固件自动回退到 Hive 里保存的灯效",
      { x: 5.15, y: 2.55, w: 4.4, h: 0.7, fontSize: 10.5, fontFace: FONT,
        color: TEXT_MUTED, lineSpacingMultiple: 1.2, margin: 0 }
    );

    s.addShape(pres.shapes.RECTANGLE, {
      x: 5.15, y: 3.35, w: 4.4, h: 0.55, fill: { color: ROW_ALT }, line: { type: "none" },
    });
    s.addShape(pres.shapes.RECTANGLE, {
      x: 5.15, y: 3.35, w: 0.05, h: 0.55, fill: { color: TEAL }, line: { type: "none" },
    });
    s.addText(
      [
        { text: "关键特性：", options: { color: TEAL, bold: true } },
        { text: "崩溃 / 退出 / 拔线都会自动还原——零残留。", options: { color: WHITE } },
      ],
      { x: 5.3, y: 3.42, w: 4.15, h: 0.42, fontSize: 10, fontFace: FONT, margin: 0 }
    );

    s.addText(
      [
        { text: "为什么不用厂商驱动？", options: { color: TEXT_MUTED } },
        { text: "开源的 Hive 网页驱动对 HID 有独占倾向，且协议不公开；我们直接复用逆向出的报文格式，任意语言几十行代码即可写灯。", options: { color: WHITE } },
      ],
      { x: 0.4, y: 4.45, w: 9.2, h: 0.6, fontSize: 10, fontFace: FONT, margin: 0 }
    );
    addFooter(s, 6);
    s.addNotes(
      "技术页讲两个点：一是报文很简单（65 字节、CRC16、17 灯一包）；" +
      "二是帧是暂态的——这是整个设计的基础，它让“交还用户配色”和“零残留退出”不需要额外代码。"
    );
  }

  // ══════════════════════════ 7 实测数据 ══════════════════════════
  {
    const s = pres.addSlide();
    s.background = { color: BG_NAVY };
    addEyebrowAndTitle(s, "实测验证", "协议不是理论上可行，是已经跑在机器上", { titleH: 0.7 });

    const stats = [
      { big: "8,400+", label: "次写入", sub: "三轮测试 · 零失败" },
      { big: "5 Hz",   label: "刷新率", sub: "帧间隔 200ms · 带宽可忽略" },
      { big: "2-3 s",  label: "自动回退", sub: "停发即还原 Hive 灯效" },
      { big: "3",      label: "个工具", sub: "真实日志状态判定通过" },
    ];
    const colW = 2.2;
    stats.forEach((st, i) => {
      const x = 0.5 + i * colW;
      s.addText(st.big, {
        x, y: 1.5, w: colW, h: 0.7, fontSize: 30, fontFace: FONT, bold: true,
        color: TEAL, align: "center", margin: 0,
      });
      s.addText(st.label, {
        x, y: 2.15, w: colW, h: 0.28, fontSize: 10, fontFace: FONT, bold: true,
        color: WHITE, align: "center", charSpacing: 4, margin: 0,
      });
      s.addText(st.sub, {
        x, y: 2.45, w: colW, h: 0.55, fontSize: 9.5, fontFace: FONT,
        color: TEXT_MUTED, align: "center", margin: 0,
      });
    });

    s.addText("现场验证过的细节", {
      x: 0.4, y: 3.2, w: 9, h: 0.3, fontSize: 11, fontFace: FONT, bold: true,
      color: TEAL, charSpacing: 5, margin: 0,
    });
    s.addText(
      [
        { text: "与 MelGeek Hive 的 7 个常驻服务并发运行，互不干扰（HID 共享打开）", options: { bullet: true, breakLine: true } },
        { text: "12 秒三色轮播目视确认：帧能压住 Hive 的重绘，无闪烁", options: { bullet: true, breakLine: true } },
        { text: "协议在 MADE68 PRO+ 与 V2 上通用（社区逆向 + 本机实测）", options: { bullet: true, breakLine: true } },
        { text: "插件启动链 344ms 返回，不拖慢会话启动；单实例锁拦截重复拉起", options: { bullet: true } },
      ],
      { x: 0.45, y: 3.52, w: 9.1, h: 1.5, fontSize: 11, fontFace: FONT,
        color: WHITE, paraSpaceAfter: 4, margin: 0 }
    );
    addFooter(s, 7);
    s.addNotes(
      "这页的数字都来自实测：三轮写入、零失败；Hive 并发无冲突；" +
      "停发 2-3 秒自动回退；三个工具的真实日志都验证过状态判定。"
    );
  }

  // ══════════════════════════ 8 工程实现 ══════════════════════════
  {
    const s = pres.addSlide();
    s.background = { color: BG_NAVY };
    addEyebrowAndTitle(s, "工程实现", "三工具检测 + 常驻守护 + 插件化接入", { titleH: 0.7 });

    // flow: 5 boxes
    const flow = ["会话日志（只读）", "Watcher ×3", "状态聚合", "灯效渲染 5Hz", "raw HID 写入"];
    const bw = 1.62, gap = 0.24, fy = 1.55;
    flow.forEach((t, i) => {
      const x = 0.42 + i * (bw + gap);
      s.addShape(pres.shapes.RECTANGLE, {
        x, y: fy, w: bw, h: 0.85, fill: { color: i === 4 ? "0B2A33" : ROW_ALT },
        line: { color: i === 4 ? TEAL : "2A3B55", width: 1 },
      });
      s.addText(t, {
        x: x + 0.05, y: fy, w: bw - 0.1, h: 0.85, fontSize: 9.5, fontFace: FONT,
        bold: true, color: i === 4 ? TEAL : WHITE, align: "center", valign: "middle", margin: 0,
      });
      if (i < 4) {
        s.addText("→", { x: x + bw, y: fy + 0.18, w: gap, h: 0.5, fontSize: 13, fontFace: FONT,
          color: TEAL, align: "center", valign: "middle", margin: 0 });
      }
    });

    s.addText("工程要点", {
      x: 0.4, y: 2.65, w: 9, h: 0.3, fontSize: 11, fontFace: FONT, bold: true,
      color: TEAL, charSpacing: 5, margin: 0,
    });
    const pts = [
      { t: "数据源全只读", d: "agi4us / Claude / Codex 的会话文件，零侵入" },
      { t: "WMI 脱离宿主", d: "hook 进程生在 Job Object 外，CLI 关闭后监视器存活" },
      { t: "单实例锁", d: "多工具同时启动只保留一个监视器，重复启动 300ms 空操作" },
      { t: "自动重连", d: "键盘拔插自动重新扫描，无需重启进程" },
    ];
    pts.forEach((p, i) => {
      const x = 0.4 + (i % 2) * 4.6;
      const y = 3.0 + Math.floor(i / 2) * 0.95;
      s.addShape(pres.shapes.OVAL, {
        x, y: y + 0.06, w: 0.16, h: 0.16, fill: { color: TEAL }, line: { type: "none" },
      });
      s.addText(p.t, { x: x + 0.26, y, w: 4.2, h: 0.3, fontSize: 12, fontFace: FONT,
        bold: true, color: WHITE, margin: 0 });
      s.addText(p.d, { x: x + 0.26, y: y + 0.3, w: 4.2, h: 0.5, fontSize: 10, fontFace: FONT,
        color: TEXT_MUTED, margin: 0 });
    });
    addFooter(s, 8);
    s.addNotes(
      "工程层面强调“不打扰”：只读日志、WMI 脱离让监视器跨会话存活、" +
      "单实例锁防重复、键盘拔插自动恢复。这些是长期运行的可靠性保证。"
    );
  }

  // ══════════════════════════ 9 可配置性 ══════════════════════════
  {
    const s = pres.addSlide();
    s.background = { color: BG_NAVY };
    addEyebrowAndTitle(s, "可配置", "颜色、区域、时长都能配，hook 也能直接下发", { titleH: 0.7 });

    s.addText("配置文件（states 每项可独立覆盖）", {
      x: 0.4, y: 1.45, w: 5.4, h: 0.3, fontSize: 10.5, fontFace: FONT, bold: true,
      color: TEAL, charSpacing: 4, margin: 0,
    });
    s.addShape(pres.shapes.RECTANGLE, {
      x: 0.4, y: 1.75, w: 5.55, h: 2.75, fill: { color: "0B1829" }, line: { type: "none" },
    });
    s.addText(
      [
        { text: '{\n  "zone": "sides",\n  "states": {\n    "running": { "color": "#00d8ff", "effect": "breath" },\n    "waiting": { "color": "#ffc800", "effect": "blink" },\n    "done":    { "color": "#00ff5a", "effect": "blink", "ttl": 10 },\n    "idle":    { "color": "#00ff5a", "effect": "static" },\n    "error":   { "color": "#ff2222", "effect": "blink" },\n    "offline": { "color": null }\n  }\n}', options: { color: TEAL } },
      ],
      { x: 0.55, y: 1.82, w: 5.25, h: 2.6, fontSize: 8.5, fontFace: MONO,
        lineSpacingMultiple: 1.1, margin: 0 }
    );
    s.addText(
      "# 路径：~/.made68-status-light/config.json\n# 完整字段与默认值见 README「配置参考」",
      { x: 0.55, y: 3.82, w: 5.25, h: 0.5, fontSize: 8.5, fontFace: MONO,
        color: TEXT_DIMMER, lineSpacingMultiple: 1.15, margin: 0 }
    );

    s.addText("hook 下发（带颜色/区域覆盖）", {
      x: 6.15, y: 1.45, w: 3.5, h: 0.3, fontSize: 10.5, fontFace: FONT, bold: true,
      color: TEAL, charSpacing: 4, margin: 0,
    });
    s.addShape(pres.shapes.RECTANGLE, {
      x: 6.15, y: 1.75, w: 3.45, h: 1.35, fill: { color: "0B1829" }, line: { type: "none" },
    });
    s.addText(
      [
        { text: "python main.py\n  --set-state waiting\n  --color ff8800\n  --zone sides\n  --ttl 60", options: { color: TEAL } },
      ],
      { x: 6.3, y: 1.85, w: 3.2, h: 1.2, fontSize: 9, fontFace: MONO, lineSpacingMultiple: 1.12, margin: 0 }
    );

    s.addText(
      [
        { text: "区域：", options: { color: TEXT_MUTED } },
        { text: "全键盘 / 键位区 / 侧板 / 前缘 / 自定义区间\n", options: { color: WHITE } },
        { text: "效果：", options: { color: TEXT_MUTED } },
        { text: "常亮 / 呼吸 / 闪烁\n", options: { color: WHITE } },
        { text: "offline 设为 null 即交还用户配色", options: { color: WHITE } },
      ],
      { x: 6.15, y: 3.22, w: 3.45, h: 0.95, fontSize: 9.5, fontFace: FONT,
        lineSpacingMultiple: 1.2, margin: 0 }
    );

    s.addShape(pres.shapes.RECTANGLE, {
      x: 0.4, y: 4.72, w: 9.2, h: 0.38, fill: { color: ROW_ALT }, line: { type: "none" },
    });
    s.addText(
      [
        { text: "设计取舍：", options: { color: TEAL, bold: true } },
        { text: "默认值即最佳实践；用户只改颜色/区域，不需要理解协议。", options: { color: WHITE } },
      ],
      { x: 0.55, y: 4.75, w: 8.9, h: 0.32, fontSize: 10.5, fontFace: FONT, margin: 0 }
    );
    addFooter(s, 9);
    s.addNotes(
      "配置层的目标是“零学习成本”：改颜色只动一个十六进制值；" +
      "hook 可以按事件精确下发状态，颜色和区域都能临时覆盖。"
    );
  }

  // ══════════════════════════ 10 生态与复用 ══════════════════════════
  {
    const s = pres.addSlide();
    s.background = { color: BG_NAVY };
    addEyebrowAndTitle(s, "开源生态", "协议、检测、接入三层都可以复用", { titleH: 0.7 });

    const cols = [
      { t: "协议层", d: "MADE68 raw HID 报文格式（65 字节 / CRC16 / 285 灯位）", note: "来自社区逆向项目，独立实现" },
      { t: "检测层", d: "三工具状态 watcher（agi4us / Claude / Codex）", note: "与 MSU2 小屏项目同源" },
      { t: "接入层", d: "插件 + hook + 单实例守护", note: "三个工具通用，SessionStart 自动拉起" },
    ];
    cols.forEach((c, i) => {
      const x = 0.4 + i * 3.15;
      s.addText(c.t, {
        x, y: 1.5, w: 2.9, h: 0.4, fontSize: 18, fontFace: FONT, bold: true,
        color: TEAL, margin: 0,
      });
      s.addShape(pres.shapes.LINE, {
        x, y: 1.95, w: 2.9, h: 0, line: { color: "2A3B55", width: 1 },
      });
      s.addText(c.d, {
        x, y: 2.1, w: 2.85, h: 1.2, fontSize: 11.5, fontFace: FONT,
        color: WHITE, lineSpacingMultiple: 1.2, margin: 0,
      });
      s.addText(c.note, {
        x, y: 3.35, w: 2.85, h: 0.45, fontSize: 9.5, fontFace: FONT,
        color: TEXT_MUTED, margin: 0,
      });
    });

    s.addText("姊妹项目", {
      x: 0.4, y: 4.0, w: 9, h: 0.3, fontSize: 11, fontFace: FONT, bold: true,
      color: TEAL, charSpacing: 5, margin: 0,
    });
    s.addShape(pres.shapes.RECTANGLE, {
      x: 0.4, y: 4.32, w: 9.2, h: 0.62, fill: { color: ROW_ALT }, line: { type: "none" },
    });
    s.addText(
      [
        { text: "MSU2_MINI 小屏监视器", options: { color: WHITE, bold: true } },
        { text: "：同一套状态判定推到 160×80 USB 小屏；键盘灯与小屏可以共存，一套判定两个设备同时显示。", options: { color: TEXT_MUTED } },
      ],
      { x: 0.55, y: 4.4, w: 8.9, h: 0.48, fontSize: 10.5, fontFace: FONT, margin: 0 }
    );
    addFooter(s, 10);
    s.addNotes(
      "开源价值在分层：协议层可移植到其他键盘；检测层和小屏项目共用；" +
      "接入层的 hook 模式对三个工具通用。任何一个团队都能按需取用。"
    );
  }

  // ══════════════════════════ 11 落地与下一步 ══════════════════════════
  {
    const s = pres.addSlide();
    s.background = { color: BG_NAVY };
    addEyebrowAndTitle(s, "落地与下一步", "已在本机运行，下一步是更多设备与工具", { titleH: 0.7 });

    s.addText("已完成", {
      x: 0.4, y: 1.45, w: 4.5, h: 0.3, fontSize: 11, fontFace: FONT, bold: true,
      color: TEAL, charSpacing: 5, margin: 0,
    });
    s.addText(
      [
        { text: "81 项单元测试全部通过（协议层 46 + 状态检测 35）", options: { bullet: true, breakLine: true } },
        { text: "真机常驻运行：5Hz 刷新、零失败、崩溃自动还原", options: { bullet: true, breakLine: true } },
        { text: "三个工具插件已注册，SessionStart 自动拉起", options: { bullet: true, breakLine: true } },
        { text: "完整中文文档：安装、配置、hook、FAQ", options: { bullet: true } },
      ],
      { x: 0.5, y: 1.78, w: 4.35, h: 1.75, fontSize: 10.5, fontFace: FONT,
        color: WHITE, paraSpaceAfter: 4, margin: 0 }
    );

    s.addText("下一步", {
      x: 5.1, y: 1.45, w: 4.5, h: 0.3, fontSize: 11, fontFace: FONT, bold: true,
      color: TEAL, charSpacing: 5, margin: 0,
    });
    s.addText(
      [
        { text: "开源上 GitHub，补充英文 README 与演示视频", options: { bullet: true, breakLine: true } },
        { text: "适配更多键盘/灯效设备（暴露 0xFF60 接口即可试）", options: { bullet: true, breakLine: true } },
        { text: "接入更多 hook 事件：错误、审批的精确判定", options: { bullet: true, breakLine: true } },
        { text: "团队推广：开箱默认配置 + 一键安装", options: { bullet: true } },
      ],
      { x: 5.2, y: 1.78, w: 4.2, h: 1.75, fontSize: 10.5, fontFace: FONT,
        color: WHITE, paraSpaceAfter: 4, margin: 0 }
    );

    s.addShape(pres.shapes.RECTANGLE, {
      x: 0.4, y: 3.75, w: 9.2, h: 0.9, fill: { color: ROW_ALT }, line: { type: "none" },
    });
    s.addShape(pres.shapes.RECTANGLE, {
      x: 0.4, y: 3.75, w: 0.05, h: 0.9, fill: { color: TEAL }, line: { type: "none" },
    });
    s.addText(
      [
        { text: "价值总结：", options: { color: TEAL, bold: true } },
        { text: "零硬件成本的开发者体验改进——状态信息常亮在视野边缘，", options: { color: WHITE } },
        { text: "让“盯进度”这件事从注意力里消失。", options: { color: WHITE, bold: true } },
      ],
      { x: 0.6, y: 3.95, w: 8.8, h: 0.55, fontSize: 12, fontFace: FONT,
        lineSpacingMultiple: 1.15, margin: 0 }
    );

    s.addText(
      "项目地址：github.com/<待填>   ·   文档：README（安装 / 配置 / FAQ / 协议附录）",
      { x: 0.4, y: 4.95, w: 9.2, h: 0.3, fontSize: 10, fontFace: FONT,
        color: TEXT_MUTED, margin: 0 }
    );
    addFooter(s, 11);
    s.addNotes(
      "收尾讲价值：零硬件成本、状态常亮在视野边缘。" +
      "项目已经可用，下一步是开源和适配更多设备；欢迎试用和反馈。"
    );
  }

  // ══════════════════════════ 12 结尾 ══════════════════════════
  {
    const s = pres.addSlide();
    s.background = { color: BG_NAVY };
    s.addShape(pres.shapes.RECTANGLE, {
      x: 0, y: 5.5, w: 10, h: 0.12, fill: { color: TEAL }, line: { type: "none" },
    });
    s.addText("谢谢", {
      x: 0.5, y: 1.9, w: 9, h: 0.5, fontSize: 15, fontFace: FONT, bold: true,
      color: TEAL, charSpacing: 10, align: "center", margin: 0,
    });
    s.addText(
      [
        { text: "让 Agent 的状态，", options: { breakLine: true } },
        { text: "永远在视野边缘" },
      ],
      { x: 0.5, y: 2.35, w: 9, h: 1.5, fontSize: 34, fontFace: FONT, bold: true,
        color: WHITE, align: "center", margin: 0 }
    );
    s.addShape(pres.shapes.LINE, {
      x: 4.25, y: 3.95, w: 1.5, h: 0, line: { color: TEAL, width: 2 },
    });
    s.addText("欢迎试用 · 提 issue · 一起适配更多设备", {
      x: 0.5, y: 4.15, w: 9, h: 0.35, fontSize: 13, fontFace: FONT,
      color: TEXT_MUTED, align: "center", margin: 0,
    });
    addFooter(s, null);
    s.addNotes("结束页：一句话收尾，欢迎试用和反馈。");
  }

  await pres.writeFile({ fileName: "made68-status-light-intro.pptx" });
}

build().catch((e) => { console.error(e); process.exit(1); });
