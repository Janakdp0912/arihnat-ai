import type { AnalysisStock } from '../../shared/types'

/** sessionStorage key for the stock shown in the Analysis tab. */
export const ANALYSIS_STOCK_KEY = 'ari-desk-analysis-stock'

/** Preselect a stock for the Analysis tab (it reads this when it opens). */
export function selectAnalysisStock(stock: AnalysisStock) {
  try {
    sessionStorage.setItem(ANALYSIS_STOCK_KEY, JSON.stringify(stock))
  } catch { /* storage blocked: the tab opens without a preselected stock */ }
}
