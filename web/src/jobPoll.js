/**
 * 后台任务轮询。两处原来的循环各写死一套预算，这里收成一处。
 *
 * 预算按任务类型传：
 *   - 推演的一句 / 出推荐方案：2 分钟（模型一句约 7–15 秒）
 *   - 敏感度扫描：8 分钟（一条底线 15–25 秒，4 条 + 分析师）
 *
 * `shouldContinue` 给「关窗 / 切换」用：返回 false 就停止轮询并返回 null。
 */
import { api } from './api'

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

export async function pollJob(jobId, {
  intervalMs = 600,
  timeoutMs = 120000,
  onStatus = () => {},
  shouldContinue = () => true,
  errorText = '任务失败',
  timeoutText = '任务等了太久，刷新看看（任务可能还在跑）',
} = {}) {
  const deadline = Date.now() + timeoutMs
  while (Date.now() < deadline) {
    if (!shouldContinue()) return null
    const st = await api.jobStatus(jobId)
    onStatus(st)
    if (st.status === 'done' || st.status === 'interrupted') return st
    if (st.status === 'error') throw new Error(st.message || errorText)
    await sleep(intervalMs)
  }
  throw new Error(timeoutText)
}
