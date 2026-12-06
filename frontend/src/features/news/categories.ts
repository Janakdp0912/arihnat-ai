/** Category keywords offered by the "+ Categories" picker. */
export const KEYWORD_CATEGORIES = [
  'Buyback', 'OFS', 'Dividend', 'Bonus', 'Split', 'Consolidation', 'Reduction',
  'Warrants', 'IPO', 'FPO', 'QIP', 'Preferential', 'Placement', 'Fundraising',
  'Financing', 'Debentures', 'NCD', 'Bonds', 'Merger', 'Acquisition', 'Demerger',
  'Amalgamation', 'Jointventure', 'Partnership', 'Divestment', 'Takeover', 'Stake',
  'Disinvestment', 'Order', 'Contract', 'Deal', 'MoU', 'Agreement', 'Project',
  'Award', 'Export', 'Supply', 'Expansion', 'CAPEX', 'Investment', 'Greenfield',
  'Brownfield', 'Modernization', 'Capacity', 'Launch', 'Revenue', 'Profit', 'Loss',
  'EBITDA', 'Margins', 'Earnings', 'Results', 'Guidance', 'Forecast', 'Appointment',
  'Resignation', 'Retirement', 'Reappointment', 'Leadership', 'Restructuring',
  'Policy', 'Regulation', 'Amendment', 'Notification', 'Circular', 'GST', 'Taxation',
  'Tariff', 'Subsidy', 'Incentive', 'PLI', 'Default', 'Repayment', 'Waiver',
  'Downgrade', 'Upgrade', 'Insolvency', 'Bankruptcy', 'NPA', 'Pledge', 'Unpledge',
  'Promoter', 'FII', 'DII', 'FPI', 'Holding', 'Blockdeal', 'Bulkdeal', 'Insider',
  'Litigation', 'Investigation', 'Penalty', 'Settlement', 'Judgement', 'Verdict',
  'Notice', 'Shutdown', 'Strike', 'Disruption', 'Production', 'Manufacturing',
  'Shortage', 'Recall', 'Resumption', 'Inflation', 'GDP', 'Repo', 'Interest',
  'Liquidity', 'Budget', 'Deficit', 'Forex', 'Reserves', 'Yield', 'Currency',
  'Sanctions', 'Geopolitics', 'Trade', 'AGM', 'EGM', 'Voting', 'Compliance',
  'Governance', 'Disclosure', 'Audit', 'Auditor', 'Monetization', 'Securitization',
  'Buyout', 'Spin-off', 'Delisting', 'Relisting', 'Reclassification', 'Resolution',
  'Arbitration', 'Refinance', 'Hedging', 'Buy-in', 'Sell-off', 'Reinvestment',
  'Impairment', 'Write-off',
]

/** Compact form used for matching: lowercase, letters and digits only. */
function term(value: string): string {
  return value.toLowerCase().replace(/[^a-z0-9]+/g, '')
}

/**
 * True when any selected category appears at a word start in the given text.
 * Token-safe matching keeps short acronyms such as PLI or IPO from matching
 * unrelated words like "compliance".
 */
export function matchesKeywords(text: string, keywords: string[]): boolean {
  if (keywords.length === 0) return true
  const tokens = text.toLowerCase().match(/[a-z0-9]+/g) || []
  const parts = new Set(tokens)
  for (let i = 0; i < tokens.length - 1; i += 1) {
    parts.add(tokens[i] + tokens[i + 1])
  }
  for (const value of keywords) {
    const key = term(value)
    if (!key || key.length < 2) continue
    if (key.length <= 3) {
      if (parts.has(key)) return true
    } else {
      for (const part of parts) {
        if (part.startsWith(key)) return true
      }
    }
  }
  return false
}
