// 可选的端到端检查，使用本机 Chrome 与 Playwright
const { chromium } = require('playwright')
const assert = require('node:assert/strict')

async function smoke() {
  const browser = await chromium.launch({channel:'chrome', headless:true})
  try {
    const page = await browser.newPage({viewport:{width:1440,height:920}})
    const errors = []
    page.on('pageerror', e => errors.push(e.message))
    await page.goto(process.env.CHECK_URL || 'http://127.0.0.1:8000/')
    await page.locator('.claims article').first().waitFor({timeout:10000})
    assert.equal(await page.locator('.claims article').count(),5)
    if (process.env.SCREENSHOT) await page.screenshot({path:process.env.SCREENSHOT,fullPage:true})
    await page.locator('.tabs select').selectOption('contradicted')
    assert.equal(await page.locator('.claims article').count(),1)
    await page.locator('.heading').click()
    await page.locator('.review').click()
    await page.locator('dialog textarea').fill('已核对原文')
    await page.locator('dialog .primary').click()
    await page.locator('.review').click()
    assert.equal(await page.locator('dialog textarea').inputValue(),'已核对原文')
    await page.keyboard.press('Escape')
    await page.getByText('原始 JSON').click()
    assert.equal(JSON.parse(await page.locator('.json').innerText()).summary.total,5)
    await page.locator('.example select').selectOption('2')
    await page.locator('.input .primary').click()
    await page.getByText('断言总数').locator('..').getByText('1').waitFor({timeout:5000})
    await page.setViewportSize({width:390,height:844})
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    await page.locator('.codebox textarea').fill('{')
    await page.locator('.input .primary').click()
    await page.locator('[role=alert]').waitFor({timeout:5000})
    assert.deepEqual(errors,[])
    console.log('UI smoke passed')
  } finally {
    await browser.close()
  }
}
smoke().catch(error=>{console.error(error);process.exitCode=1})
