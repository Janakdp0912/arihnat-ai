"""Brokerage research reports: discovery, PDF reading, AI extraction and
company-wise consolidation for the Reports tab (India only for now).

Stages, each saved on the report row so a failed run resumes:

    discover -> download -> extract text -> AI read -> match stock -> consolidate
"""
