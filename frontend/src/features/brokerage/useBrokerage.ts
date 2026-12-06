import { useEffect, useState } from 'react'
import { api } from '../../shared/api'
import type { BrokerageReport } from '../../shared/types'
import type { Notify } from '../../app/useBanner'

// The modal for brokerage headlines in the News feed. Brokerage calls
// themselves live in the Brokerage tab (the Reports pipeline).
export function useBrokerage({ notify }: { notify: Notify }) {
  const [reportId, setReportId] = useState<number | null>(null)
  const [reportDetail, setReportDetail] = useState<BrokerageReport | null>(null)

  useEffect(() => {
    if (reportId === null) return
    let live = true
    setReportDetail(null)
    api.reportDetail(reportId)
      .then((value) => { if (live) setReportDetail(value) })
      .catch((error) => { if (live) notify((error as Error).message, 'error') })
    return () => { live = false }
  }, [reportId, notify])

  return {
    reportId, reportDetail, openReport: setReportId, closeReport: () => setReportId(null),
  }
}
