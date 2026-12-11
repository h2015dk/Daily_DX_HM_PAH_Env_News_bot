"""
設定檔：搜尋關鍵字、優先順序、篩選參數。
要增減關鍵字或調整優先順序，只改這個檔案即可。
"""

# ── 每日數量 ──────────────────────────────────────────────
N_DOMESTIC = 3          # 國內新聞則數
N_FOREIGN = 3           # 國外新聞則數
LOOKBACK_DAYS = 2       # 先抓近 2 天；不足再放寬
FALLBACK_DAYS = 7       # 放寬上限
MAX_CANDIDATES_TO_LLM = 90   # 第一階段送給 Claude 分類的候選上限
TOP_PER_REGION_FOR_FETCH = 7 # 每區抓全文、寫摘要的候選數（> 3，留給第二階段淘汰）

# ── 優先順序（數字越小越優先）──────────────────────────────
# 使用者指定 1~6；7~8 為補充類別
CATEGORIES = {
    1: "焚化爐／鋼鐵業",
    2: "各國法規",
    3: "BAT／BREF 文件",
    4: "意外事故",
    5: "專家學者發言",
    6: "環團記者會",
    7: "監測調查／研究報告",
    8: "其他相關",
}

# Flex Message 類別標籤顏色
CATEGORY_COLORS = {
    1: "#C0392B",
    2: "#1F618D",
    3: "#117A65",
    4: "#D35400",
    5: "#6C3483",
    6: "#B7950B",
    7: "#2E4053",
    8: "#566573",
}

# ── 搜尋關鍵字 ────────────────────────────────────────────
# 國內：Google News / Bing News 繁中（臺灣）
QUERIES_ZH = [
    "戴奧辛",
    "焚化爐 戴奧辛",
    "焚化廠 排放 超標",
    "鋼鐵 空污 重金屬",
    "中鋼 污染",
    "電弧爐 戴奧辛",
    "燒結 戴奧辛",
    "重金屬 污染",
    "汞 排放",
    "鉛 污染",
    "鎘 污染",
    "多環芳香烴",
    "苯駢芘",
    "PAHs 污染",
    "集塵灰",
    "飛灰 重金屬",
    "排放標準 環境部 預告",
    "環境部 空氣污染物排放標準",
]

# 國外：英文
QUERIES_EN = [
    "dioxin",
    "dioxins emissions",
    "incinerator dioxin",
    "waste incinerator emissions",
    "waste-to-energy plant emissions",
    "steel plant emissions heavy metals",
    "sinter plant dioxin",
    "electric arc furnace emissions",
    "mercury emissions rule",
    "heavy metal pollution",
    "lead contamination smelter",
    "cadmium pollution",
    "PAH pollution",
    "polycyclic aromatic hydrocarbons",
    "benzo(a)pyrene",
    "BREF best available techniques",
    "Industrial Emissions Directive",
    "EPA MACT rule hazardous air pollutants",
]

# ── 關鍵字預篩（標題或摘要須至少命中一個，才送 Claude）────────
PREFILTER_KEYWORDS = [
    # 中文
    "戴奧辛", "呋喃", "重金屬", "汞", "鉛", "鎘", "砷", "鉻", "鎳", "銅", "鋅",
    "多環芳香烴", "苯駢芘", "苯并芘", "PAH", "焚化", "鋼鐵", "電弧爐", "燒結",
    "集塵灰", "飛灰", "底渣", "煉鋼", "排放標準",
    # 英文（小寫比對）
    "dioxin", "furan", "pcdd", "pcdf", "heavy metal", "mercury", "lead ", "cadmium",
    "arsenic", "chromium", "nickel", "pah", "polycyclic", "benzo(a)pyrene",
    "benzo[a]pyrene", "incinerat", "waste-to-energy", "energy-from-waste", "steel",
    "smelter", "arc furnace", "sinter", "bref", "best available techniques",
    "industrial emissions", "mact", "hazardous air pollutant",
]

# ── Claude API ───────────────────────────────────────────
DEFAULT_MODEL = "claude-sonnet-5-5"   # 可用環境變數 ANTHROPIC_MODEL 覆蓋
MAX_ARTICLE_CHARS = 3500              # 每篇全文送入 Claude 的上限字數
