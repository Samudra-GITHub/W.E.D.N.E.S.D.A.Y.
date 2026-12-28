import assert from 'node:assert/strict';
import test from 'node:test';

import { _resetEarthQueueForTest, describeAction, failSentBatches, queueEarthActions, recordBatchResults, takeWaitingBatches, validateEarthAction } from '../src/services/earthActions.ts';
import { _resetEarthModeForTest, bodyForMode, currentMode, noteBody, requestedBodyNow, setEarthMode } from '../src/services/earthMode.ts';
import { toMoonSiteRecord } from '../src/services/moonActions.ts';

const reset = () => {
  _resetEarthQueueForTest();
  _resetEarthModeForTest();
};

test('Moon actions go through the same desktop check as Earth actions', () => {
  assert.deepEqual(validateEarthAction({ type: 'set_body', body: 'moon' }), { type: 'set_body', body: 'moon' });
  assert.deepEqual(validateEarthAction({ type: 'moon_preset', preset: 'apollo_region' }), { type: 'moon_preset', preset: 'apollo_region' });
  for (const raw of [
    { type: 'set_body', body: 'mars' },
    { type: 'moon_preset', preset: 'dark_side' },
    { type: 'moon_focus', latitude: -91, longitude: 0 },
    { type: 'moon_layer', layer: 'everything', enabled: true },
    { type: 'select_moon', id: '<script>' },
    { type: 'show_moon_sites', sites: new Array(201).fill({}) },
  ]) {
    assert.equal(validateEarthAction(raw), null, JSON.stringify(raw).slice(0, 60));
  }
});

test('a spacecraft without at least two samples is never sent', () => {
  const action = validateEarthAction({
    type: 'show_moon_spacecraft',
    spacecraft: [
      { id: 'lro', samples: [{}, {}] },
      { id: 'capstone', samples: [] },
    ],
  });
  assert.deepEqual(action.spacecraft.map((c) => c.id), ['lro']);
});

test('a site with no published location is listed but never drawn', () => {
  const base = { id: 'nssdca:luna-10', name: 'Luna 10', kind: 'disposal_impact', layers: ['impacts'], mission_type: 'orbiter', agency: 'USSR', year: 1966, source: 'NSSDCA' };
  assert.equal(toMoonSiteRecord({ ...base, precision: 'unknown' }), null);
  const drawn = toMoonSiteRecord({ ...base, precision: 'approximate', latitude: 1, longitude: 2, mission_url: 'https://nssdc.gsfc.nasa.gov/x' });
  assert.equal(drawn.url, 'https://nssdc.gsfc.nasa.gov/x');
  assert.equal(drawn.latitude, 1);
});

test('asking for the Moon switches the World screen to Moon mode, and back', () => {
  reset();
  queueEarthActions([{ type: 'set_body', body: 'moon' }, { type: 'moon_preset', preset: 'far_side' }], 'Ask');
  assert.equal(requestedBodyNow(), 'moon');
  assert.equal(bodyForMode('moon'), 'moon');
  queueEarthActions([{ type: 'set_body', body: 'earth' }], 'Ask');
  assert.equal(requestedBodyNow(), 'earth');
  const sent = takeWaitingBatches().flatMap((b) => b.actions.map((a) => describeAction(a)));
  assert.deepEqual(sent, ['Travel to the Moon', 'Moon camera to far side', 'Return to Earth']);
});

test('leaving the Moon from the Earth screen puts the mode back to live', () => {
  reset();
  setEarthMode('moon');
  noteBody('moon');
  noteBody('earth');
  assert.equal(bodyForMode('live'), 'earth');
  assert.equal(requestedBodyNow(), 'earth');
});

test('a Moon that could not start puts the screen back to Earth', () => {
  reset();
  const id = queueEarthActions([{ type: 'set_body', body: 'moon' }], 'Travel to the Moon');
  assert.equal(currentMode(), 'moon');
  takeWaitingBatches();
  recordBatchResults(id, [{ type: 'set_body', ok: false, error: 'The Moon could not start' }]);
  assert.equal(currentMode(), 'live');
});

test('a failed switch leaves a newer request alone', () => {
  reset();
  const id = queueEarthActions([{ type: 'set_body', body: 'moon' }], 'first');
  takeWaitingBatches();
  queueEarthActions([{ type: 'set_body', body: 'moon' }], 'again');
  recordBatchResults(id, [{ type: 'set_body', ok: false }]);
  assert.equal(currentMode(), 'moon');
});

test('requests sent to an Earth that restarted are failed, and waiting ones are kept', () => {
  reset();
  queueEarthActions([{ type: 'set_body', body: 'moon' }], 'lost');
  takeWaitingBatches();
  queueEarthActions([{ type: 'return_global' }], 'waiting');
  failSentBatches();
  assert.equal(currentMode(), 'live');
  assert.deepEqual(takeWaitingBatches().map((b) => b.label), ['waiting']);
});
