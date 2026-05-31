#!/usr/bin/env node
/**
 * 公考雷达 - 广东地区每日招聘信息搜集工具
 * 使用 Playwright 真实浏览器绕过阿里云 WAF 反爬
 */

const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

// ===== 配置 =====
const CONFIG = {
  regionId: 2129,
  regionName: '广东省',
  baseUrl: `https://www.gongkaoleida.com/area/2129`,
  // 目标日期（前一天）
  daysAgo: 1,
  // 分类关键字（按优先级从高到低）
  categories: {
    '拟录取名单': {
      keywords: ['拟录用', '拟录取', '拟转任', '拟聘用', '拟递补', '拟录用人员', '拟聘用人员', '拟聘人员', '录用人员名单', '拟录用人员名单'],
      icon: '✅',
      description: '各单位拟录取人员公示名单',
    },
    '成绩公示': {
      keywords: ['成绩公示', '成绩公布', '成绩公告', '笔试成绩', '面试成绩', '综合成绩', '总成绩', '考试成绩'],
      icon: '📊',
      description: '笔试/面试/综合成绩公布',
    },
    '招聘公告': {
      keywords: ['招聘', '招考', '公开招聘', '公开选用', '公开选调', '公开遴选'],
      icon: '📋',
      description: '各单位/事业单位招聘公告',
    },
  },
  // 单位名称提取模式
  unitDelimiters: ['关于', '2025', '2026', '2027', '公开', '面向', '春季', '夏季', '秋季', '冬季', '上半年', '下半年'],
  maxPages: 10,
  outputDir: 'output',
};

const OUTPUT_HTML = 'index.html';
const OUTPUT_JSON = 'data.json';

// ===== 工具函数 =====

function getYesterday() {
  const d = new Date();
  d.setDate(d.getDate() - CONFIG.daysAgo);
  return d.toISOString().split('T')[0]; // YYYY-MM-DD
}

function extractUnitName(title) {
  let clean = title;
  if (clean.startsWith('关于')) clean = clean.substring(2);

  let minPos = clean.length;
  for (const delim of CONFIG.unitDelimiters) {
    const pos = clean.indexOf(delim);
    if (pos > 0 && pos < minPos) minPos = pos;
  }

  if (minPos > 0 && minPos < clean.length) {
    return clean.substring(0, minPos).trim();
  }
  return clean.substring(0, 20).trim();
}

function classifyArticle(title) {
  for (const [catName, catInfo] of Object.entries(CONFIG.categories)) {
    for (const kw of catInfo.keywords) {
      if (title.includes(kw)) return { category: catName, icon: catInfo.icon };
    }
  }
  return { category: null, icon: null };
}

function parseTimeTag(timeText) {
  timeText = timeText.trim();

  // 标准日期格式 YYYY-MM-DD
  if (/^\d{4}-\d{2}-\d{2}$/.test(timeText)) {
    return timeText;
  }

  // X小时前
  const hoursMatch = timeText.match(/(\d+)小时前/);
  if (hoursMatch) {
    const hours = parseInt(hoursMatch[1]);
    const d = new Date();
    d.setHours(d.getHours() - hours);
    return d.toISOString().split('T')[0];
  }

  // 默认今天
  return new Date().toISOString().split('T')[0];
}

function getNowStr() {
  return new Date().toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai' });
}

// ===== 主抓取逻辑 =====

async function fetchRenderedHTML(page, url) {
  /** 使用 Playwright 获取 JS 渲染后的完整 HTML */
  try {
    await page.goto(url, { waitUntil: 'networkidle', timeout: 30000 });
    // 等待页面内容加载
    await page.waitForTimeout(2000);
    return await page.content();
  } catch (e) {
    console.error(`  ❌ 页面加载失败: ${e.message}`);
    return null;
  }
}

function parseArticlesFromHTML(html) {
  /** 从 HTML 中解析公告列表 */
  const articles = [];

  // 使用简单的正则匹配提取 li > h5 > a 结构
  // 匹配模式: <li>...<h5>...<i class="notice-label">[地区]</i>...<i class="notice-label">[类型]</i>...<a href="...article/..." title="标题">标题</a>...</h5>...<time>日期</time>...</li>

  // 更稳健的方式：找所有 a[href*="/article/"] 并提取上下文
  const articleLinkPattern = /<a\s+href="(https:\/\/www\.gongkaoleida\.com\/article\/\d+)"\s+target="_blank"\s+title="([^"]*)"[^>]*>/g;

  let match;
  while ((match = articleLinkPattern.exec(html)) !== null) {
    const url = match[1];
    const title = match[2];

    // 从该链接往前找 notice-label
    const beforeText = html.substring(Math.max(0, match.index - 500), match.index);

    // 提取地区标签（第一个 notice-label）
    const regionMatch = beforeText.match(/<i\s+class="notice-label">\[([^\]]+)\]<\/i>/g);
    let region = '';
    let examType = '';
    if (regionMatch) {
      const r1 = regionMatch[0]?.match(/\[([^\]]+)\]/);
      region = r1 ? r1[1] : '';
      if (regionMatch.length > 1) {
        const r2 = regionMatch[1]?.match(/\[([^\]]+)\]/);
        examType = r2 ? r2[1] : '';
      }
    }

    // 提取时间标签（从该链接往后找 time）
    const afterText = html.substring(match.index, match.index + 500);
    const timeMatch = afterText.match(/<time[^>]*>([^<]*)<\/time>/);
    const timeText = timeMatch ? timeMatch[1] : '';
    const date = parseTimeTag(timeText);

    // 提取单位名称
    const unit = extractUnitName(title);

    articles.push({
      title,
      url,
      date,
      region,
      examType,
      unit: unit || region || '未知单位',
    });
  }

  return articles;
}

async function scrapeAllArticles(page, targetDate) {
  /** 抓取所有页面直到超出日期范围，自动去重 */
  const allArticles = [];
  const seenUrls = new Set();

  // 尝试多种分页参数模式
  const pageParams = [
    null,                // 第 1 页：无参数
    { p: 2 }, { p: 3 }, { p: 4 }, { p: 5 },
    { page: 2 }, { page: 3 }, { page: 4 }, { page: 5 },
  ];

  let previousCount = -1;

  for (let i = 0; i < pageParams.length && i < CONFIG.maxPages; i++) {
    const params = pageParams[i];
    const pageLabel = params ? `参数=${JSON.stringify(params)}` : '默认(第1页)';

    console.log(`  📄 正在抓取 (${pageLabel})...`);

    const url = params
      ? `${CONFIG.baseUrl}?${new URLSearchParams(params).toString()}`
      : CONFIG.baseUrl;

    const html = await fetchRenderedHTML(page, url);
    if (!html) {
      console.log(`    加载失败，停止翻页`);
      break;
    }

    const articles = parseArticlesFromHTML(html);
    if (!articles.length) {
      console.log(`    无数据，停止翻页`);
      break;
    }

    // 去重：仅保留未见过的文章
    const newArticles = articles.filter(a => !seenUrls.has(a.url));
    for (const a of newArticles) seenUrls.add(a.url);

    const dates = new Set(articles.map(a => a.date));
    console.log(`    获取到 ${articles.length} 条（新增 ${newArticles.length} 条），日期: ${[...dates].sort().reverse().join(', ')}`);

    // 筛选目标日期的文章
    const matching = newArticles.filter(a => a.date === targetDate);
    allArticles.push(...matching);

    // 如果没有新文章（全部重复），说明分页无效，停止
    if (newArticles.length === 0) {
      console.log(`    无新文章出现，分页可能不适用，停止翻页`);
      break;
    }

    // 如果最早日期早于目标日期且无匹配，停止
    const allDates = [...dates].sort();
    if (allDates.length && allDates[allDates.length - 1] < targetDate && !matching.length) {
      console.log(`    已超出目标日期范围，停止翻页`);
      break;
    }
  }

  return allArticles;
}

// ===== HTML 生成 =====

function generateHTML(articlesByCategory, targetDate, updateTime) {
  const total = Object.values(articlesByCategory).reduce((sum, arr) => sum + arr.length, 0);

  let html = `<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>广东公考雷达 - 每日招聘信息汇总</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body {
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
            background: #f5f6f8;
            color: #333;
            line-height: 1.6;
        }
        .container { max-width: 1200px; margin: 0 auto; padding: 20px; }
        .header {
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white; padding: 30px; border-radius: 12px;
            margin-bottom: 24px; text-align: center;
        }
        .header h1 { font-size: 24px; margin-bottom: 8px; }
        .header .subtitle { font-size: 14px; opacity: 0.9; }
        .header .update-time { font-size: 12px; opacity: 0.7; margin-top: 8px; }
        .summary { display: flex; gap: 16px; margin-bottom: 24px; flex-wrap: wrap; }
        .summary-card {
            background: white; border-radius: 10px; padding: 16px 24px;
            flex: 1; min-width: 150px; text-align: center;
            box-shadow: 0 2px 8px rgba(0,0,0,0.06);
        }
        .summary-card .count { font-size: 32px; font-weight: bold; color: #667eea; }
        .summary-card .label { font-size: 13px; color: #888; margin-top: 4px; }
        .category-section {
            background: white; border-radius: 10px; padding: 20px;
            margin-bottom: 20px; box-shadow: 0 2px 8px rgba(0,0,0,0.06);
        }
        .category-title {
            font-size: 18px; font-weight: bold; margin-bottom: 4px;
            padding-bottom: 12px; border-bottom: 2px solid #f0f0f0;
        }
        .category-desc { font-size: 13px; color: #999; margin-bottom: 12px; }
        table { width: 100%; border-collapse: collapse; }
        th, td { padding: 10px 12px; text-align: left; border-bottom: 1px solid #f0f0f0; font-size: 14px; }
        th { background: #fafbfc; font-weight: 600; color: #555; font-size: 13px; white-space: nowrap; }
        tr:hover { background: #f8f9ff; }
        td.title { max-width: 400px; }
        td.title a { color: #333; text-decoration: none; }
        td.title a:hover { color: #667eea; text-decoration: underline; }
        .exam-badge { display: inline-block; padding: 2px 8px; border-radius: 4px; font-size: 12px; background: #eef0ff; color: #667eea; }
        .empty-message { text-align: center; color: #999; padding: 30px; font-size: 15px; }
        .footer { text-align: center; color: #bbb; font-size: 12px; padding: 20px; }
        @media (max-width: 768px) {
            .container { padding: 10px; }
            .header { padding: 20px; }
            .header h1 { font-size: 18px; }
            th, td { font-size: 12px; padding: 8px 6px; }
            td.title { max-width: 200px; }
        }
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h1>📡 广东公考雷达 - 每日招聘信息汇总</h1>
            <div class="subtitle">数据来源：公考雷达 · 广东省站 | 目标日期：${targetDate}</div>
            <div class="update-time">更新时间：${updateTime}</div>
        </div>
        <div class="summary">
            <div class="summary-card">
                <div class="count">${total}</div>
                <div class="label">📊 全部公告</div>
            </div>
`;

  for (const [catName, catInfo] of Object.entries(CONFIG.categories)) {
    const count = (articlesByCategory[catName] || []).length;
    html += `
            <div class="summary-card">
                <div class="count">${count}</div>
                <div class="label">${catInfo.icon} ${catName}</div>
            </div>`;
  }

  html += `
        </div>
`;

  // 各类别表格
  for (const [catName, catInfo] of Object.entries(CONFIG.categories)) {
    const catArticles = articlesByCategory[catName] || [];
    html += `
        <div class="category-section">
            <div class="category-title">${catInfo.icon} ${catName}</div>
            <div class="category-desc">${catInfo.description} · 共 ${catArticles.length} 条</div>
`;

    if (!catArticles.length) {
      html += `            <div class="empty-message">当日暂无${catName}</div>\n`;
    } else {
      html += `
            <table>
                <thead>
                    <tr>
                        <th style="width:12%">地区</th>
                        <th style="width:20%">发文单位</th>
                        <th style="width:36%">公告标题</th>
                        <th style="width:10%">考试类型</th>
                        <th style="width:10%">发布日期</th>
                        <th style="width:12%">详情</th>
                    </tr>
                </thead>
                <tbody>`;

      for (const a of catArticles) {
        html += `
                    <tr>
                        <td>${escapeHTML(a.region)}</td>
                        <td>${escapeHTML(a.unit)}</td>
                        <td class="title"><a href="${escapeHTML(a.url)}" target="_blank" title="${escapeHTML(a.title)}">${escapeHTML(a.title)}</a></td>
                        <td><span class="exam-badge">${escapeHTML(a.examType)}</span></td>
                        <td>${escapeHTML(a.date)}</td>
                        <td><a href="${escapeHTML(a.url)}" target="_blank" style="color:#667eea;text-decoration:none;">查看 →</a></td>
                    </tr>`;
      }

      html += `
                </tbody>
            </table>`;
    }

    html += `
        </div>`;
  }

  html += `
        <div class="footer">
            🤖 自动生成于 ${updateTime} · 数据来源：<a href="https://www.gongkaoleida.com/area/${CONFIG.regionId}" target="_blank">公考雷达广东省站</a> · 仅供个人参考使用
        </div>
    </div>
</body>
</html>`;

  return html;
}

function escapeHTML(str) {
  const map = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
  return String(str).replace(/[&<>"']/g, c => map[c]);
}

// ===== 主函数 =====

async function main() {
  const targetDate = getYesterday();
  const updateTime = getNowStr();

  console.log('============================================================');
  console.log(`📡 公考雷达 - 广东地区每日招聘信息搜集`);
  console.log(`📅 目标日期: ${targetDate}（前一天）`);
  console.log(`📍 目标地区: ${CONFIG.regionName}（ID: ${CONFIG.regionId}）`);
  console.log(`🕐 执行时间: ${updateTime}`);
  console.log('============================================================\n');

  // 启动浏览器
  console.log('🌐 启动浏览器...');
  const browser = await chromium.launch({
    headless: true,
    args: [
      '--no-sandbox',
      '--disable-setuid-sandbox',
      '--disable-blink-features=AutomationControlled',
    ],
  });

  const context = await browser.newContext({
    userAgent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
    viewport: { width: 1920, height: 1080 },
  });

  const page = await context.newPage();

  try {
    // 抓取数据
    console.log('🔍 开始抓取数据...');
    const allArticles = await scrapeAllArticles(page, targetDate);
    console.log(`\n✅ 共获取 ${allArticles.length} 条目标日期的公告\n`);

    // 分类
    const articlesByCategory = {};
    for (const catName of Object.keys(CONFIG.categories)) {
      articlesByCategory[catName] = [];
    }
    const uncategorized = [];

    for (const article of allArticles) {
      const { category } = classifyArticle(article.title);
      if (category && articlesByCategory[category]) {
        articlesByCategory[category].push(article);
      } else {
        uncategorized.push(article);
      }
    }

    // 打印统计
    for (const [catName, catArticles] of Object.entries(articlesByCategory)) {
      const icon = CONFIG.categories[catName].icon;
      console.log(`  ${icon} ${catName}: ${catArticles.length} 条`);
    }
    if (uncategorized.length) {
      console.log(`\n  ⚠️ 未分类: ${uncategorized.length} 条`);
      for (const a of uncategorized) {
        console.log(`     - ${a.title.substring(0, 60)}...`);
      }
    }
    console.log();

    // 保存 JSON
    const jsonData = {
      update_time: updateTime,
      target_date: targetDate,
      region: CONFIG.regionName,
      total: allArticles.length,
      by_category: articlesByCategory,
      uncategorized,
    };

    const jsonPath = path.join(CONFIG.outputDir, OUTPUT_JSON);
    fs.writeFileSync(jsonPath, JSON.stringify(jsonData, null, 2));
    console.log(`💾 数据已保存至: ${jsonPath}`);

    // 生成 HTML
    const html = generateHTML(articlesByCategory, targetDate, updateTime);
    const htmlPath = path.join(CONFIG.outputDir, OUTPUT_HTML);
    fs.writeFileSync(htmlPath, html);
    console.log(`🌐 网页已生成: ${htmlPath}`);

    console.log('\n============================================================');
    console.log('✅ 任务完成！');
    console.log(`   打开网页: file://${path.resolve(htmlPath)}`);
    console.log('============================================================');

  } finally {
    await browser.close();
  }
}

main().catch(err => {
  console.error('❌ 运行错误:', err);
  process.exit(1);
});
