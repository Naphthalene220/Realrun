import { execFile } from 'node:child_process'
import { homedir } from 'node:os'
import { promisify } from 'node:util'

const run = promisify(execFile)
const cli = homedir() + '/.codex/skills/zju/scripts/zju.ts'
const now = new Date()
const local = new Date(now.getTime() + 8 * 3600000).toISOString()
const day = local.slice(0, 10)
if (day !== '2026-12-23' || local.slice(11, 16) < '08:00' || local.slice(11, 16) >= '09:35') {
  console.log('outside-class')
  process.exit(0)
}

async function read(command, select) {
  try {
    const { stdout } = await run(process.execPath, [cli, ...command.split(' ')], {
      env: { ...process.env, TRANSPORT: 'direct' }, timeout: 25000
    })
    const result = JSON.parse(stdout)
    if (!result.ok) throw new Error()
    return select(result.data)
  } catch {
    return { error: command + ' 查询失败' }
  }
}

const [active, history, todos, stream, captions] = await Promise.all([
  read('xuezai rollcall status', d => d),
  read('xuezai rollcall history --course 普通物理', d =>
    d.courses.flatMap(c => c.records.filter(r => r.time.startsWith(day)))),
  read('xuezai todos --course 普通物理', d => d.todos),
  read('zhiyun live status', d => d.courses.filter(c => c.course.includes('普通物理'))
    .map(c => ({ status: c.status, lastCaptionAt: c.lastCaptionAt, error: c.error }))),
  read('zhiyun live text --course 普通物理', d => ({
    status: d.status, text: d.text, preview: d.preview, gaps: d.gaps
  }))
])
console.log(JSON.stringify({ time: local.slice(0, 19), active, history, todos, stream, captions }))
