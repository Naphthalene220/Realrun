// Regenerate the Windows icon from the same vector used by the workbench.
import { chromium } from 'playwright-core'
import { mkdir, readFile, writeFile } from 'node:fs/promises'

const svg = await readFile(new URL('../public/realrun.svg', import.meta.url), 'utf8')
const sizes = [16, 24, 32, 48, 64, 128, 256]
const browser = await chromium.launch({ channel: process.env.REALRUN_BROWSER || 'chrome', headless: true })
try {
  const page = await browser.newPage()
  await page.setContent('<style>body{margin:0}svg{width:100vw;height:100vh;display:block}</style>' + svg)
  const header = Buffer.alloc(6 + sizes.length * 16)
  header.writeUInt16LE(1, 2)
  header.writeUInt16LE(sizes.length, 4)
  const frames = []
  let offset = header.length
  for (const [index, size] of sizes.entries()) {
    await page.setViewportSize({ width: size, height: size })
    const png = await page.screenshot({ omitBackground: true })
    const row = 6 + index * 16
    header[row] = header[row + 1] = size % 256
    header.writeUInt16LE(1, row + 4)
    header.writeUInt16LE(32, row + 6)
    header.writeUInt32LE(png.length, row + 8)
    header.writeUInt32LE(offset, row + 12)
    frames.push(png)
    offset += png.length
  }
  const assets = new URL('../../assets/', import.meta.url)
  await mkdir(assets, { recursive: true })
  await writeFile(new URL('RealRun.ico', assets), Buffer.concat([header, ...frames]))
} finally {
  await browser.close()
}
