def validate_review_content(verdict: str, text: str):
    if verdict not in ["LIKE", "DISLIKE"]:
        raise ValueError("Verdict must be LIKE or DISLIKE")
    if not text or len(text.strip()) < 10:
        raise ValueError("Explanatory text is mandatory and must be at least 10 characters")