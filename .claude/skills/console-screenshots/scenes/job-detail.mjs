// docs/web-console/images/job-detail.png: a test idea job whose steps follow the run,
// with two steps, the AI answer and one idea opened. The job comes from an override.
const L = (at, message, details, level = 'info') =>
  details ? { at, level, message, details } : { at, level, message }
const step = (name, detail, started, finished, lines, extra = {}) => ({
  name, detail, status: 'succeeded', started_at: started, finished_at: finished,
  done: null, total: null, lines, dropped: 0, ...extra,
})
const t = (s) => `2026-12-14T09:${s}+00:00`

const job = {
  job_id: 'j1', agent_key: 'generate_test_ideas', project_key: '2', project_name: 'Dream Car',
  root_key: '215636', root_uid: 'TT-215636', item_ids: ['TT-215636'], status: 'succeeded',
  progress: { done: 1, total: 1, text: null }, error: null, warnings: [], report_type: null, report: null,
  created_at: t('14:02'), updated_at: t('15:11'), finished_at: t('15:11'),
  steps: [
    step('Precheck', null, t('14:02'), t('14:03'), [
      L(t('14:02'), "Precheck of agent 'generate_test_ideas' on ElementType.TESTTHEME '215636' in project 'Dream Car'"),
      L(t('14:03'), 'Precheck passed in 0.41 s: 1 items to process, 0 warnings'),
    ]),
    step('Prepare', 'gpt-5.5', t('14:03'), t('14:03'), [
      L(t('14:03'), "Agent started | agent='generate_test_ideas' | project='Dream Car'"),
    ]),
    step('Loading the requirements', 'Discounts', t('14:03'), t('14:06'), [
      L(t('14:03'), 'TestBench GET /api/2/projects/2/testThemes/215636 -> 200 in 0.04 s'),
      L(t('14:04'), 'TestBench PATCH /api/2/projects/2/specifications/314903 -> 200 in 1.12 s'),
      L(t('14:06'), '3 requirements loaded', [
        'ER_WHY297 Automatic discount for loyal customers',
        'ER_WHY298 Discount limit per order',
        'ER_WHY299 Discount shown on the invoice',
      ]),
    ]),
    step('Collecting the context', 'Discounts', t('14:06'), t('14:07'), [
      L(t('14:06'), 'TestBench POST /api/2/projects/2/tovs/60007/structure -> 200 in 0.15 s'),
      L(t('14:07'), '1 test themes and 2 test case sets already below the theme', [
        'Invoice', 'Discounts/Discount of 10%', 'Discounts/No discount for new customers',
      ]),
    ]),
    step('Grouping the requirements', '3 requirements', t('14:07'), t('14:21'), [
      L(t('14:07'), 'AI call #1 (TestIdeaResult · step grouping): sent to gpt-5.5, 2 messages, 8412 characters'),
      L(t('14:21'), 'AI call #1 (TestIdeaResult · step grouping): answer after 13.6 s, 618 characters, 2310 input / 196 output tokens'),
      L(t('14:21'), 'Answer of the AI', [
        'Group 1: Discount thresholds',
        '- ER_WHY297, ER_WHY298: the discount depends on the customer status and is capped per order.',
        'Group 2: Invoice',
        '- ER_WHY299: the granted discount appears as its own line on the invoice.',
      ]),
    ]),
    step('Generating test ideas', '3 requirements', t('14:21'), t('15:08'), [
      L(t('14:21'), 'AI call #2 (TestIdeaResult · step test_ideas): sent to gpt-5.5, 2 messages, 9105 characters'),
      L(t('15:08'), 'AI call #2 (TestIdeaResult · step test_ideas): answer after 46.8 s, 5320 characters, 2795 input / 1480 output tokens'),
      L(t('15:08'), 'The AI suggested 4 test ideas'),
      L(t('15:08'), 'Thresholds / Discount at the upper limit (ER_WHY297, ER_WHY298)', [
        'It should be tested that the discount never exceeds the limit per order.',
        'Preconditions', '- A loyal customer with an order above the limit',
        'Steps', '1. Place the order', 'Checks', '- Check that the discount equals the limit',
      ]),
      L(t('15:08'), 'Thresholds / Discount just below the limit (ER_WHY297, ER_WHY298)', ['It should be tested that a discount below the limit is granted in full.']),
      L(t('15:08'), 'Discount for a new customer (ER_WHY297)', ['It should be tested that a new customer gets no loyalty discount.']),
      L(t('15:08'), 'Discount line on the invoice (ER_WHY299)', ['It should be tested that the invoice lists the discount as its own line.']),
    ], { done: 1, total: 1 }),
    step('Checking the test ideas', null, t('15:08'), t('15:08'), [
      L(t('15:08'), '4 of 4 test ideas kept', [
        'Thresholds / Discount at the upper limit', 'Thresholds / Discount just below the limit',
        'Discount for a new customer', 'Discount line on the invoice',
      ]),
    ]),
    step('Creating test case sets', 'Discounts', t('15:08'), t('15:10'), [
      L(t('15:09'), 'TestBench POST /api/2/projects/2/tovs/60007/testCaseSets -> 201 in 0.31 s'),
      L(t('15:10'), '4 test case sets created'),
    ]),
    step('Writing back to TestBench', 'Discounts', t('15:10'), t('15:11'), [
      L(t('15:11'), 'TestBench PATCH /api/2/projects/2/specifications/314903 -> 200 in 0.52 s'),
    ]),
  ],
}

export default {
  out: 'job-detail.png',
  now: '2026-12-14T10:20:00+01:00',
  overrides: { '/admin/api/jobs/j1': job },
  route: '/admin/jobs/j1',
  ready: 'Grouping the requirements',
  async run(page) {
    for (const name of ['Grouping the requirements', 'Generating test ideas'])
      await page.locator('button', { hasText: name }).first().click()
    await page.locator('button', { hasText: 'Answer of the AI' }).first().click()
    await page.locator('button', { hasText: 'Thresholds / Discount at the upper limit' }).first().click()
    await page.evaluate(() =>
      document.querySelectorAll('*').forEach((e) => {
        if (e.scrollTop) e.scrollTop = 0
      }),
    )
  },
}
