import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { matchReplay, POLICY, runFlow, verdictOutcome } from './loop.mjs';

const fail = { kind: 'verdict', status: 'failed' };
const pass = { kind: 'verdict', status: 'passed' };

test('a low-confidence fail hands off instead of ending the run', () => {
  assert.equal(verdictOutcome(fail, { confidence: 0.3, margin: 0.05 }, POLICY), 'uncertain_fail');
});

test('a clear fail ends the run', () => {
  assert.equal(verdictOutcome(fail, { confidence: 0.9, margin: 0.8 }, POLICY), 'failed');
});

test('a fail at 0.50 with margin 0.30 is clear by the margin rule', () => {
  assert.equal(verdictOutcome(fail, { confidence: 0.5, margin: 0.3 }, POLICY), 'failed');
});

test('a pass verdict below the goal-met bar always goes to the host', () => {
  for (const confidence of [0.1, 0.5, 0.99]) assert.equal(verdictOutcome(pass, { confidence, margin: confidence }, POLICY), 'uncertain_pass');
});

const press = label => ({ kind: 'press', description: `Tap button "${label}".`, label });
const screen = (...labels) => labels.map((label, i) => ({ id: `a${i}`, ...press(label) }));

test('a path with a handoff gap replays up to the gap, then hands back to Jev', () => {
  const path = [press('Account'), { kind: 'handoff', note: 'Tap "Settings" -> changed' }, press('Language'), { kind: 'end', captures: [] }];
  const first = matchReplay(screen('Account', 'Language'), path, 0);
  assert.equal(first.match.label, 'Account');
  assert.equal(first.cursor, 1);
  // "Language" is on screen too, but re-syncing must not skip what the host did at the gap.
  const second = matchReplay(screen('Account', 'Language'), path, first.cursor);
  assert.equal(second.stop, 'handoff');
  assert.equal(second.planned.note, 'Tap "Settings" -> changed');
});

test('re-sync never crosses a gap from the step before it', () => {
  const path = [press('Intro'), { kind: 'handoff', note: null }, press('Language'), { kind: 'end' }];
  assert.equal(matchReplay(screen('Language'), path, 0).stop, 'diverged');
});

test('re-sync still skips an already-satisfied step without a gap', () => {
  const path = [press('Intro'), press('Language'), { kind: 'end' }];
  const step = matchReplay(screen('Language'), path, 0);
  assert.equal(step.skipped, 1);
  assert.equal(step.cursor, 2);
});

test('the end of the path stops the replay', () => {
  assert.equal(matchReplay(screen('Any'), [{ kind: 'end', captures: ['x'] }], 0).stop, 'end');
});

const generic = [
  { id: 'wait', kind: 'wait', description: 'Wait.' },
  { id: 'back', kind: 'back', description: 'Go back one screen.' },
  { id: 'scroll_down', kind: 'scroll', direction: 'down', description: 'Scroll down.' },
  { id: 'scroll_up', kind: 'scroll', direction: 'up', description: 'Scroll up.' },
];
const full = (...labels) => [...generic, ...screen(...labels)];
const step = kind => ({ ...generic.find(a => a.kind === kind) });

test('a missing tap is never skipped for a scroll, a wait or back', () => {
  for (const kind of ['scroll', 'wait', 'back']) {
    const path = [press('Settings'), step(kind), press('Developer'), { kind: 'end' }];
    const answer = matchReplay(full(), path, 0);
    assert.equal(answer.match.id, 'wait');
    assert.deepEqual([answer.planned.label, answer.cursor, answer.skipped, answer.again], ['Settings', 0, 0, 1]);
  }
  // A labelled back button shows on every pushed screen, so it says no more than the generic "back".
  const path = [press('Sounds'), press('Back to Settings'), { kind: 'end' }];
  assert.equal(matchReplay(full('Back to Settings'), path, 0).match.id, 'wait');
});

test('after a scroll it scrolls on until the tap shows', () => {
  const path = [press('Settings'), step('scroll'), press('Developer'), press('Load'), { kind: 'end' }];
  // "Load" is on screen too: the missing tap is further down, so it is looked for, not skipped.
  const on = matchReplay(full('Load'), path, 2);
  assert.equal(on.match.id, 'scroll_down');
  assert.deepEqual([on.planned.label, on.cursor, on.skipped, on.again], ['Developer', 2, 0, 1]);
  const found = matchReplay(full('Developer'), path, 2, on.again);
  assert.equal(found.match.label, 'Developer');
  assert.equal(found.cursor, 3);
  assert.equal(matchReplay(full(), path, 2, 7).again, 8);
  assert.equal(matchReplay(full('Load'), path, 2, 8).stop, 'diverged');
});

test('with no scroll before it, it waits twice, then diverges', () => {
  const path = [press('Settings'), press('Developer'), { kind: 'end' }];
  const first = matchReplay(full(), path, 1);
  assert.deepEqual([first.match.id, first.cursor, first.again], ['wait', 1, 1]);
  const second = matchReplay(full(), path, 1, first.again);
  assert.deepEqual([second.match.id, second.cursor, second.again], ['wait', 1, 2]);
  assert.equal(matchReplay(full(), path, 1, second.again).stop, 'diverged');
});

test('looking ahead to a labelled tap or field works past a scroll', () => {
  const path = [press('Intro'), step('scroll'), press('Developer'), { kind: 'end' }];
  const ahead = matchReplay(full('Developer'), path, 0);
  assert.deepEqual([ahead.match.label, ahead.cursor, ahead.skipped], ['Developer', 3, 2]);
});

const scrollDown = { kind: 'scroll', direction: 'down', description: 'Scroll down to reveal more content on this screen.' };

// A phone with one long list: `row` shows only `at` scrolls down, and the list ends at `bottom`. Jev scrolls up to the row
// and taps it, or asks for help the first `helps` times.
async function phone({ row = 'Developer', at, bottom = 20, maxSteps, capture = [] }, use) {
  const acts = [], shots = [];
  let y = 0, opened = false, asked = 0, helps = 0;
  const nodes = labels => labels.map((label, i) => ({ index: i + 1, ref: `e${i}`, type: 'Button', label, rect: { x: 0, y: 60 * i, width: 300, height: 44 } }));
  const look = () => ({ nodes: nodes(opened ? ['Loaded'] : [`Row ${y}`, ...(y === at ? [row] : [])]) });
  let before = '';
  const device = {
    session: 's', target: { platform: 'ios' }, open: async () => { y = 0; opened = false; return null; }, close: async () => {},
    snapshot: async () => look(), screenshot: async () => { shots.push(y); },
    observeAfter: async () => { const now = JSON.stringify(look()); const changed = now !== before; before = now; return { ms: 1, changed, snapshot: look() }; },
    act: async a => {
      before = JSON.stringify(look());
      acts.push(a.label ?? a.direction ?? a.kind);
      if (a.kind === 'scroll') y = Math.max(0, Math.min(bottom, y + (a.direction === 'down' ? 1 : -1)));
      if (a.label === row) opened = true;
    },
  };
  const jev = { warm: async () => {}, step: async ({ actions }) => {
    asked++;
    const choice = helps-- > 0 ? 'need_help' : opened ? 'done_pass' : actions.find(a => a.label === row)?.id ?? 'scroll_up';
    return { choice, confidence: 1, margin: 1, goalMet: opened ? 1 : 0, latencyMs: 0, captureProbabilities: Object.fromEntries(capture.map(c => [c.id, 0])), probabilities: {} };
  } };
  const runDir = await mkdtemp(join(tmpdir(), 'app-pilot-loop-'));
  const flow = { id: 'f', app: 'a', goal: 'g', inputs: {}, labels: {}, capture, allow: [], maxSteps };
  const run = async (replay, { resume = false, askForHelp = 0 } = {}) => {
    acts.length = 0; shots.length = 0; asked = 0; helps = askForHelp;
    const state = await runFlow({ flow, device, jev, runDir, replay, resume });
    return { state, acts: [...acts], shots: [...shots], asked };
  };
  try { await use(run); } finally { await rm(runDir, { recursive: true, force: true }); }
}

test('a run scrolls on for a missing tap within its step limit, and records the path as it was', async () => {
  const capture = [{ id: 'developer-row', when: 'The row Developer.', threshold: 0.85 }];
  await phone({ at: 5, maxSteps: 3, capture }, async run => {
    const { state, acts, shots, asked } = await run([scrollDown, { ...press('Developer'), captures: ['developer-row'] }, { kind: 'end' }]);
    assert.equal(state.result.status, 'passed');
    assert.deepEqual(acts, [...Array(5).fill('down'), 'Developer']);
    assert.deepEqual(state.path.map(s => s.kind), ['scroll', 'press', 'end']);
    assert.equal(asked, 1);
    // One picture, of the screen that shows the row, none while looking for it.
    assert.deepEqual(shots, [5]);
  });
});

test('a run stops scrolling for a tap that is gone, and the recording it then makes replays', async () => {
  // The row is there from the first scroll on, under a new name.
  await phone({ row: 'Advanced', at: 1, maxSteps: 30 }, async run => {
    const first = await run([scrollDown, press('Developer'), { kind: 'end' }]);
    assert.deepEqual(first.acts, [...Array(9).fill('down'), ...Array(8).fill('up'), 'Advanced']);
    assert.equal(first.state.result.status, 'passed');
    const second = await run(first.state.path);
    assert.equal(second.state.result.status, 'passed');
    assert.equal(second.asked, 1);
  });
  // At the end of the list the scrolls move nothing, so they are not recorded: a replay would stop there.
  await phone({ row: 'Advanced', at: 1, bottom: 3, maxSteps: 30 }, async run => {
    const first = await run([scrollDown, press('Developer'), { kind: 'end' }]);
    assert.deepEqual(first.state.path.map(s => s.direction ?? s.kind), ['down', 'down', 'down', 'up', 'up', 'press', 'end']);
    assert.equal((await run(first.state.path)).state.result.status, 'passed');
  });
});

test('a resumed run keeps its step limit after looking again', async () => {
  await phone({ row: 'Advanced', at: 9, maxSteps: 8 }, async run => {
    const first = await run([scrollDown, press('Developer'), { kind: 'end' }], { askForHelp: 1 });
    assert.equal(first.state.result.status, 'needs_help');
    const resumed = await run(null, { resume: true });
    assert.equal(resumed.state.result.status, 'passed');
  });
});
