# 公考雷达 - 广东地区每日招聘信息搜集工具
# 配置文件

# 目标地区 ID（2129 = 广东省）
REGION_ID = 2129

# 地区名称
REGION_NAME = "广东省"

# 目标页面 URL
BASE_URL = f"https://www.gongkaoleida.com/area/{REGION_ID}"

# 信息分类关键字配置
# 注意：按优先级从高到低匹配，匹配到第一个即停止

CATEGORIES = {
    "拟录取名单": {
        "keywords": [
            "拟录用", "拟录取", "拟转任", "拟聘用", "拟递补",
            "拟录用人员", "拟聘用人员", "拟聘人员",
            "录用人员名单", "拟录用人员名单",
        ],
        "icon": "✅",
        "description": "各单位拟录取人员公示名单",
    },
    "成绩公示": {
        "keywords": [
            "成绩公示", "成绩公布", "成绩公告",
            "笔试成绩", "面试成绩", "综合成绩",
            "总成绩", "考试成绩",
        ],
        "icon": "📊",
        "description": "笔试/面试/综合成绩公布",
    },
    "招聘公告": {
        "keywords": [
            "招聘", "招考", "公开招聘", "公开选用",
            "公开选调", "公开遴选",
        ],
        "icon": "📋",
        "description": "各单位/事业单位招聘公告",
    },
}

# 前一天信息搜集（0 = 今天, 1 = 昨天, 依此类推）
DAYS_AGO = 1

# 每页抓取的文章数量（分页参数）
PAGE_SIZE = 30

# 最大抓取页数（防止无限循环）
MAX_PAGES = 10

# 输出目录
OUTPUT_DIR = "output"

# HTML 输出文件名
OUTPUT_HTML = "index.html"

# JSON 输出文件名（备份）
OUTPUT_JSON = "data.json"

# 请求头（模拟浏览器访问）
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Referer": "https://www.gongkaoleida.com/",
}

# 单位名称提取模式（从标题中提取发文单位）
# 单位名称通常出现在标题开头，在 "关于"、"202"、"公开"、"招聘" 等词之前
UNIT_PATTERNS = [
    "关于", "2025", "2026", "2027", "公开", "面向",
    "春季", "夏季", "秋季", "冬季", "上半年", "下半年",
]
