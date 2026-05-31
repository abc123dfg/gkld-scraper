#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
公考雷达 - 广东地区每日招聘信息搜集工具
从 gongkaoleida.com 广东子页面抓取前一天新发布的招聘公告、拟录取名单和成绩公示。
"""

import re
import json
import os
import sys
from datetime import datetime, timedelta
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

# 导入配置
import config

# 设置工作目录为脚本所在目录
os.chdir(os.path.dirname(os.path.abspath(__file__)))

# 确保输出目录存在
os.makedirs(config.OUTPUT_DIR, exist_ok=True)


def get_yesterday():
    """获取前一天的日期（YYYY-MM-DD 格式）"""
    today = datetime.now()
    yesterday = today - timedelta(days=config.DAYS_AGO)
    return yesterday.strftime("%Y-%m-%d")


def fetch_page(url, params=None):
    """
    获取页面 HTML 内容
    返回 BeautifulSoup 对象，失败返回 None
    """
    try:
        resp = requests.get(
            url,
            params=params,
            headers=config.HEADERS,
            timeout=30,
        )
        resp.raise_for_status()
        resp.encoding = "utf-8"
        return BeautifulSoup(resp.text, "html.parser")
    except requests.RequestException as e:
        print(f"  ❌ 请求失败: {url} - {e}")
        return None


def extract_unit_name(title):
    """
    从公告标题中提取发文单位名称。
    单位名称通常出现在标题开头，在特定关键词之前结束。

    示例：
    - "深圳市福田区2026年6月公开选用机关事业单位辅助人员..." → "深圳市福田区"
    - "茂名市农业文化旅游集团有限公司2026年春季公开招聘..." → "茂名市农业文化旅游集团有限公司"
    - "关于陆丰市公安局2026年公开招聘..." → "陆丰市公安局"
    """
    # 先去掉开头的 "关于"
    clean_title = title
    if clean_title.startswith("关于"):
        clean_title = clean_title[2:]

    # 找到单位名称结束的位置
    min_pos = len(clean_title)
    for pattern in config.UNIT_PATTERNS:
        pos = clean_title.find(pattern)
        if pos > 0 and pos < min_pos:
            min_pos = pos

    if min_pos > 0 and min_pos < len(clean_title):
        return clean_title[:min_pos].strip()

    # 如果没找到分隔关键词，取标题前20个字符
    return clean_title[:20].strip()


def classify_article(title):
    """
    根据标题关键词对公告进行分类。
    按优先级从高到低匹配，返回分类名称和图标。
    返回 (category_name, icon) 或 (None, None)
    """
    for cat_name, cat_info in config.CATEGORIES.items():
        for keyword in cat_info["keywords"]:
            if keyword in title:
                return cat_name, cat_info["icon"]
    return None, None


def parse_time_tag(time_tag):
    """
    解析 <time> 标签的内容，返回标准化日期字符串 (YYYY-MM-DD)。
    - "2026-05-31" → "2026-05-31"
    - "3小时前" → 今天的日期
    - "24小时前" → 昨天的日期
    """
    text = time_tag.get_text(strip=True)

    # 标准日期格式
    if re.match(r'^\d{4}-\d{2}-\d{2}$', text):
        return text

    # "X小时前" 格式
    if "小时前" in text:
        hours_match = re.search(r'(\d+)', text)
        if hours_match:
            hours = int(hours_match.group(1))
            pub_time = datetime.now() - timedelta(hours=hours)
            return pub_time.strftime("%Y-%m-%d")
        # 默认今天
        return datetime.now().strftime("%Y-%m-%d")

    # 其他格式，默认返回今天
    return datetime.now().strftime("%Y-%m-%d")


def scrape_area_page(page=1):
    """
    抓取广东地区页面的一页数据。
    返回文章列表，每项为 dict: { title, url, time, region, exam_type, unit }
    """
    soup = fetch_page(config.BASE_URL, params={"page": page} if page > 1 else None)
    if not soup:
        return []

    articles = []

    # 查找公告列表项 - 结构为 li > h5 > a
    list_items = soup.select("li h5 a[href*='/article/']")

    for a_tag in list_items:
        title = a_tag.get("title", "").strip() or a_tag.get_text(strip=True)
        url = a_tag.get("href", "")
        if not title or not url:
            continue

        # 确保 URL 是完整链接
        if url.startswith("/"):
            url = f"https://www.gongkaoleida.com{url}"

        # 获取父节点中的地区标签和考试类型标签
        h5 = a_tag.parent
        labels = h5.select("i.notice-label") if h5 else []

        region = ""
        exam_type = ""
        for label in labels:
            text = label.get_text(strip=True)
            # 去掉方括号
            text = text.strip("[]")
            if not region:
                region = text
            else:
                exam_type = text

        # 获取时间标签
        li = h5.parent if h5 else None
        time_tag = li.select_one("time") if li else None
        time_str = parse_time_tag(time_tag) if time_tag else ""

        # 提取单位名称
        unit = extract_unit_name(title)

        articles.append({
            "title": title,
            "url": url,
            "date": time_str,
            "region": region,
            "exam_type": exam_type,
            "unit": unit or region or "未知单位",
        })

    return articles


def scrape_all_pages(target_date):
    """
    抓取所有页面，直到找到的公告日期早于目标日期。
    返回符合目标日期的所有文章列表。
    """
    all_articles = []

    for page in range(1, config.MAX_PAGES + 1):
        print(f"  📄 正在抓取第 {page} 页...")
        articles = scrape_area_page(page)

        if not articles:
            print(f"    第 {page} 页无数据，停止翻页")
            break

        # 检查所有文章的日期
        dates_on_page = set(a["date"] for a in articles)
        print(f"    获取到 {len(articles)} 条公告，日期范围: {', '.join(sorted(dates_on_page, reverse=True))}")

        # 筛选目标日期
        matching = [a for a in articles if a["date"] == target_date]
        all_articles.extend(matching)

        # 如果本页最早日期已经早于目标日期，且没有目标日期的数据，停止翻页
        all_dates = list(dates_on_page)
        if all_dates and max(all_dates) < target_date:
            print(f"    已超出目标日期范围，停止翻页")
            break

        # 如果本页没有任何目标日期的文章，且最新日期已经早于目标日期，停止
        min_date = min(dates_on_page) if dates_on_page else ""
        if min_date and min_date < target_date and not matching:
            print(f"    已超出目标日期范围，停止翻页")
            break

    return all_articles


def generate_html(articles_by_category, target_date, update_time):
    """
    生成展示网页 HTML。
    articles_by_category: { 分类名: [文章列表] }
    """
    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>广东公考雷达 - 每日招聘信息汇总</title>
    <style>
        * {{ margin: 0; padding: 0; box-sizing: border-box; }}
        body {{
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
            background: #f5f6f8;
            color: #333;
            line-height: 1.6;
        }}
        .container {{
            max-width: 1200px;
            margin: 0 auto;
            padding: 20px;
        }}
        .header {{
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            padding: 30px;
            border-radius: 12px;
            margin-bottom: 24px;
            text-align: center;
        }}
        .header h1 {{
            font-size: 24px;
            margin-bottom: 8px;
        }}
        .header .subtitle {{
            font-size: 14px;
            opacity: 0.9;
        }}
        .header .update-time {{
            font-size: 12px;
            opacity: 0.7;
            margin-top: 8px;
        }}
        .summary {{
            display: flex;
            gap: 16px;
            margin-bottom: 24px;
            flex-wrap: wrap;
        }}
        .summary-card {{
            background: white;
            border-radius: 10px;
            padding: 16px 24px;
            flex: 1;
            min-width: 150px;
            text-align: center;
            box-shadow: 0 2px 8px rgba(0,0,0,0.06);
        }}
        .summary-card .count {{
            font-size: 32px;
            font-weight: bold;
            color: #667eea;
        }}
        .summary-card .label {{
            font-size: 13px;
            color: #888;
            margin-top: 4px;
        }}
        .category-section {{
            background: white;
            border-radius: 10px;
            padding: 20px;
            margin-bottom: 20px;
            box-shadow: 0 2px 8px rgba(0,0,0,0.06);
        }}
        .category-title {{
            font-size: 18px;
            font-weight: bold;
            margin-bottom: 4px;
            padding-bottom: 12px;
            border-bottom: 2px solid #f0f0f0;
        }}
        .category-desc {{
            font-size: 13px;
            color: #999;
            margin-bottom: 12px;
        }}
        table {{
            width: 100%;
            border-collapse: collapse;
        }}
        th, td {{
            padding: 10px 12px;
            text-align: left;
            border-bottom: 1px solid #f0f0f0;
            font-size: 14px;
        }}
        th {{
            background: #fafbfc;
            font-weight: 600;
            color: #555;
            font-size: 13px;
            white-space: nowrap;
        }}
        tr:hover {{
            background: #f8f9ff;
        }}
        td.title {{
            max-width: 400px;
        }}
        td.title a {{
            color: #333;
            text-decoration: none;
        }}
        td.title a:hover {{
            color: #667eea;
            text-decoration: underline;
        }}
        .exam-badge {{
            display: inline-block;
            padding: 2px 8px;
            border-radius: 4px;
            font-size: 12px;
            background: #eef0ff;
            color: #667eea;
        }}
        .empty-message {{
            text-align: center;
            color: #999;
            padding: 30px;
            font-size: 15px;
        }}
        .footer {{
            text-align: center;
            color: #bbb;
            font-size: 12px;
            padding: 20px;
        }}
        @media (max-width: 768px) {{
            .container {{ padding: 10px; }}
            .header {{ padding: 20px; }}
            .header h1 {{ font-size: 18px; }}
            th, td {{ font-size: 12px; padding: 8px 6px; }}
            td.title {{ max-width: 200px; }}
        }}
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h1>📡 广东公考雷达 - 每日招聘信息汇总</h1>
            <div class="subtitle">数据来源：公考雷达 · 广东省站 | 目标日期：{target_date}</div>
            <div class="update-time">更新时间：{update_time}</div>
        </div>

        <div class="summary">
"""

    # 汇总卡片
    total = sum(len(v) for v in articles_by_category.values())
    html += f"""
            <div class="summary-card">
                <div class="count">{total}</div>
                <div class="label">📊 全部公告</div>
            </div>
"""
    for cat_name, cat_info in config.CATEGORIES.items():
        count = len(articles_by_category.get(cat_name, []))
        html += f"""
            <div class="summary-card">
                <div class="count">{count}</div>
                <div class="label">{cat_info.get('icon', '📌')} {cat_name}</div>
            </div>
"""

    html += """
        </div>
"""

    # 各类别表格
    for cat_name, cat_info in config.CATEGORIES.items():
        cat_articles = articles_by_category.get(cat_name, [])
        icon = cat_info.get("icon", "📌")
        desc = cat_info.get("description", "")

        html += f"""
        <div class="category-section">
            <div class="category-title">{icon} {cat_name}</div>
            <div class="category-desc">{desc} · 共 {len(cat_articles)} 条</div>
"""

        if not cat_articles:
            html += f"""
            <div class="empty-message">当日暂无{cat_name}</div>
"""
        else:
            html += """
            <table>
                <thead>
                    <tr>
                        <th style="width:15%">地区</th>
                        <th style="width:20%">发文单位</th>
                        <th style="width:35%">公告标题</th>
                        <th style="width:10%">考试类型</th>
                        <th style="width:10%">发布日期</th>
                        <th style="width:10%">详情</th>
                    </tr>
                </thead>
                <tbody>
"""
            for a in cat_articles:
                html += f"""
                    <tr>
                        <td>{a['region']}</td>
                        <td>{a['unit']}</td>
                        <td class="title"><a href="{a['url']}" target="_blank" title="{a['title']}">{a['title']}</a></td>
                        <td><span class="exam-badge">{a['exam_type']}</span></td>
                        <td>{a['date']}</td>
                        <td><a href="{a['url']}" target="_blank" style="color:#667eea;text-decoration:none;">查看 →</a></td>
                    </tr>"""

            html += """
                </tbody>
            </table>
"""

        html += """
        </div>
"""

    html += f"""
        <div class="footer">
            🤖 自动生成于 {update_time} · 数据来源：<a href="https://www.gongkaoleida.com/area/{config.REGION_ID}" target="_blank">公考雷达广东省站</a> · 仅供个人参考使用
        </div>
    </div>
</body>
</html>
"""
    return html


def main():
    """主函数"""
    target_date = get_yesterday()
    update_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    print("=" * 60)
    print(f"📡 公考雷达 - 广东地区每日招聘信息搜集")
    print(f"📅 目标日期: {target_date}（前一天）")
    print(f"📍 目标地区: {config.REGION_NAME}（ID: {config.REGION_ID}）")
    print(f"🕐 执行时间: {update_time}")
    print("=" * 60)
    print()

    # 1. 抓取数据
    print("🔍 开始抓取数据...")
    all_articles = scrape_all_pages(target_date)
    print(f"\n✅ 共获取 {len(all_articles)} 条目标日期的公告\n")

    # 2. 分类
    articles_by_category = {}
    for cat_name in config.CATEGORIES:
        articles_by_category[cat_name] = []

    uncategorized = []
    for article in all_articles:
        cat_name, icon = classify_article(article["title"])
        if cat_name:
            articles_by_category[cat_name].append(article)
        else:
            uncategorized.append(article)

    # 打印统计信息
    for cat_name, cat_articles in articles_by_category.items():
        icon = config.CATEGORIES[cat_name].get("icon", "📌")
        print(f"  {icon} {cat_name}: {len(cat_articles)} 条")

    if uncategorized:
        print(f"\n  ⚠️ 未分类: {len(uncategorized)} 条（可能不属于目标三类）")
        for a in uncategorized:
            print(f"     - {a['title'][:60]}...")

    # 3. 保存 JSON 数据
    json_path = os.path.join(config.OUTPUT_DIR, config.OUTPUT_JSON)
    json_data = {
        "update_time": update_time,
        "target_date": target_date,
        "region": config.REGION_NAME,
        "total": len(all_articles),
        "by_category": {
            cat_name: articles_by_category[cat_name]
            for cat_name in config.CATEGORIES
        },
        "uncategorized": uncategorized,
    }
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(json_data, f, ensure_ascii=False, indent=2)
    print(f"\n💾 数据已保存至: {json_path}")

    # 4. 生成 HTML
    html = generate_html(articles_by_category, target_date, update_time)
    html_path = os.path.join(config.OUTPUT_DIR, config.OUTPUT_HTML)
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"🌐 网页已生成: {html_path}")

    print("\n" + "=" * 60)
    print("✅ 任务完成！")
    print(f"   打开网页: file://{os.path.abspath(html_path)}")
    print("=" * 60)

    return all_articles


if __name__ == "__main__":
    main()
