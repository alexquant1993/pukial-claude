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

// A phone whose list shows "Developer" after `hidden` scrolls; the screen looks the same until then.
async function replayOn({ hidden, maxSteps }) {
  const acts = [];
  let scrolls = 0, opened = false;
  const nodes = labels => labels.map((label, i) => ({ index: i + 1, ref: `e${i}`, type: 'Button', label, rect: { x: 0, y: 60 * i, width: 300, height: 44 } }));
  const look = () => ({ ms: 1, changed: true, snapshot: { nodes: nodes(opened ? ['Loaded'] : ['About', ...(scrolls >= hidden ? ['Developer'] : [])]) } });
  const device = {
    session: 's', target: { platform: 'ios' }, open: async () => null, close: async () => {},
    snapshot: async () => look().snapshot, observeAfter: async () => look(),
    act: async a => { acts.push(a.label ?? a.kind); if (a.kind === 'scroll') scrolls++; if (a.label === 'Developer') opened = true; },
  };
  const asked = [];
  const jev = { warm: async () => {}, step: async ({ actions }) => {
    asked.push(actions.length);
    return { choice: opened ? 'done_pass' : 'need_help', confidence: 1, margin: 1, goalMet: opened ? 1 : 0, latencyMs: 0, captureProbabilities: {}, probabilities: {} };
  } };
  const scroll = { kind: 'scroll', direction: 'down', description: 'Scroll down to reveal more content on this screen.' };
  const runDir = await mkdtemp(join(tmpdir(), 'app-pilot-loop-'));
  try {
    const flow = { id: 'f', app: 'a', goal: 'g', inputs: {}, labels: {}, capture: [], allow: [], maxSteps };
    const state = await runFlow({ flow, device, jev, runDir, replay: [scroll, press('Developer'), { kind: 'end' }] });
    return { state, acts, asked };
  } finally { await rm(runDir, { recursive: true, force: true }); }
}

test('a run scrolls on for a missing tap within its step limit, and records the path as it was', async () => {
  const { state, acts, asked } = await replayOn({ hidden: 5, maxSteps: 3 });
  assert.equal(state.result.status, 'passed');
  assert.deepEqual(acts, [...Array(5).fill('scroll'), 'Developer']);
  assert.deepEqual(state.path.map(s => s.kind), ['scroll', 'press', 'end']);
  assert.equal(asked.length, 1);
});

test('a run stops scrolling for a tap that is gone, and Jev takes over', async () => {
  const { state, acts, asked } = await replayOn({ hidden: Infinity, maxSteps: 3 });
  assert.equal(acts.length, 9);
  assert.equal(asked.length, 1);
  assert.equal(state.result.reason, 'jev_requested_help');
});
