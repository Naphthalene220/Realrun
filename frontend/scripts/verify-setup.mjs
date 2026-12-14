// Isolated first-run test for the packaged desktop. Never boots or connects to a device.
import { strict as assert } from 'node:assert'
import { spawn } from 'node:child_process'
import { mkdtemp, readFile, realpath, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { setTimeout as delay } from 'node:timers/promises'
import { chromium } from 'playwright-core'

const [directory, expected = 'ios'] = process.argv.slice(2)
if (!directory || !['ios', 'android'].includes(expected)) throw Error('Supply the bundle directory and ios or android.')
const storage = await mkdtemp(join(tmpdir(), 'realrun-first-run-'))
const connection = join(storage, 'server.json')
const desktop = spawn(resolve(directory, 'iOSRealRun.exe'), ['--serve', '--connection-file', connection], {
  env: { ...process.env, IOSREALRUN_DATA_DIR: storage }, windowsHide: true, stdio: 'ignore',
})
let launchError
desktop.once('error', error => { launchError = error })
let browser

async function waitForServer() {
  for (let i = 0; i < 300; i++) {
    if (launchError) throw launchError
    if (desktop.exitCode !== null) throw Error('Desktop did not start: ' + desktop.exitCode)
    try { return JSON.parse(await readFile(connection, 'utf8')) } catch { await delay(100) }
  }
  throw Error('No server connection file written')
}

try {
  const config = await waitForServer()
  const state = async () => {
    const result = await fetch(config.origin + '/api/state', { headers: { authorization: 'Bearer ' + config.token } })
    assert(result.ok)
    return result.json()
  }
  const first = await state()
  assert.equal(first.settings.backend, expected)
  assert.equal(first.settings.android_enabled, expected === 'android' ? 'yes' : 'no')
  assert.equal(first.busy, false)
  assert.equal(first.point.target, null)
  assert.equal(Math.round(1000 / Number(first.settings.speed)), 300)
  assert.equal(first.home.label, '浙江大学紫金港校区')
  browser = await chromium.launch({ channel: process.env.REALRUN_BROWSER || 'chrome', headless: true, args: ['--disable-gpu'] })
  const page = await browser.newPage({ viewport: { width: 960, height: 680 }, reducedMotion: 'reduce' })
  page.setDefaultTimeout(12000)
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  // A local coordinate or a campus alias must remain usable if all external tiles fail.
  await page.route('https://**/*', route => route.abort())
  const button = name => page.getByRole('button', { name, exact: true })
  const toggle = page.getByRole('switch', { name: 'Android 虚拟手机' })
  const change = async enabled => {
    await toggle.click()
    await page.waitForFunction(value => document.querySelector('[role=switch]')?.getAttribute('aria-checked') === String(value), enabled)
    await page.reload()
    await page.getByTestId('start-run').waitFor()
    assert.equal(await button('应用').count(), Number(enabled))
    assert.equal(await button('Android').count(), Number(enabled))
    const snapshot = await state()
    assert.equal(snapshot.settings.backend, enabled ? 'android' : 'ios')
    assert.equal(snapshot.settings.android_enabled, enabled ? 'yes' : 'no')
    assert.equal(snapshot.busy, false)
    assert.equal(snapshot.device.status, 'unknown')
  }
  await page.goto(config.url)
  await page.getByTestId('start-run').waitFor()
  assert(await page.locator('.brand img').evaluate(async img => {
    await img.decode()
    return img.complete && img.naturalWidth > 0
  }))
  assert.equal(await button('应用').count(), Number(expected === 'android'))
  assert.equal(await page.locator('.run-sidebar').evaluate(el => getComputedStyle(el).animationName), 'none')
  await button('定点定位').click()
  const map = page.getByTestId('world-map')
  await map.locator('.world-marker').waitFor()
  await map.locator('.leaflet-offline-pane path').first().waitFor({ state: 'attached' })
  assert.equal(await map.getAttribute('data-zoom'), '15')
  assert.match(await page.locator('.point-coordinates').innerText(), /30\.305078, 120\.075343/)
  const centre = await map.evaluate(el => {
    const canvas = el.getBoundingClientRect()
    const pin = el.querySelector('.world-marker').getBoundingClientRect()
    return [pin.x + pin.width / 2 - canvas.x - canvas.width / 2, pin.bottom - canvas.y - canvas.height / 2]
  })
  assert(centre.every(p => Math.abs(p) < 2), 'Campus marker not centered')
  await button('全球视图').click()
  await page.locator('[data-zoom="2"]').waitFor()
  await button('回到紫金港').click()
  await page.locator('[data-zoom="15"]').waitFor()
  const search = page.getByRole('searchbox')
  for (const [query, result] of [['-33.8688, 151.2093', /-33\.868800/], ['浙大紫金港', /30\.305078/]]) {
    await search.fill(query)
    await search.press('Enter')
    await page.locator('.point-results button').first().click()
    assert.match(await page.locator('.point-coordinates').innerText(), result)
  }
  assert.equal((await state()).point.target, null)
  await page.emulateMedia({ reducedMotion: 'no-preference' })
  await button('设置').click()
  await change(expected !== 'android')
  assert.notEqual(await page.locator('.run-sidebar').evaluate(el => getComputedStyle(el).animationName), 'none')
  await button('设置').click()
  await change(expected === 'android')
  const missing = await fetch(config.origin + '/api/settings', {
    method: 'POST', headers: {authorization: 'Bearer ' + config.token, 'Content-Type': 'application/json'},
    body: JSON.stringify({backend: 'android', sdk: join(storage, 'Missing-SDK')}),
  })
  assert(missing.ok)
  await page.reload()
  await button('准备 Android').click()
  const download = button('下载并准备 Android')
  await download.waitFor()
  assert(await download.isDisabled())
  assert.equal(await page.locator('.android-download input').isChecked(), false)
  assert.match(await page.locator('.android-download').innerText(), /2\.20 GB/)
  assert.equal((await state()).busy, false)
  if (process.env.REALRUN_VERIFY_SCREENSHOT) {
    await page.waitForTimeout(350)
    await page.screenshot({path: process.env.REALRUN_VERIFY_SCREENSHOT})
  }
  assert.deepEqual(errors, [])
  console.log(JSON.stringify({ version: first.version, firstRun: expected, settingsSurviveReload: true,
    centered: first.home, offlineSearch: true, noGpsSent: true, motionPreference: true }))
} finally {
  await browser?.close()
  if (desktop.pid && desktop.exitCode === null) {
    const exited = new Promise(resolve => desktop.once('exit', resolve))
    desktop.kill()
    await exited
  }
  // The directory was reserved by mkdtemp and contains only this run's disposable preferences.
  const registered = await realpath(storage)
  assert(registered.startsWith(join(await realpath(tmpdir()), 'realrun-first-run-')))
  await rm(registered, { recursive: true, force: true, maxRetries: 3 })
}
