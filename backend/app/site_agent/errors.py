class AdapterRuleError(ValueError):
    """页面已取得，但保存的解析函数无法识别结构；允许交给 AI 修复。"""
