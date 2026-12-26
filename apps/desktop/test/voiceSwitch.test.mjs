import test from 'node:test';
import assert from 'node:assert/strict';
import { rememberVoiceAllowed, transcribeAudio, voiceAllowed } from '../src/services/voiceApi.ts';

/** A backend that starts with voice off, as the real one does. */
const withBackend = async (run) => {
  const saved = { fetch: globalThis.fetch, storage: Object.getOwnPropertyDescriptor(globalThis, 'localStorage') };
  const store = new Map();
  Object.defineProperty(globalThis, 'localStorage', {
    configurable: true,
    value: { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, v) },
  });
  let enabled = false;
  const calls = [];
  globalThis.fetch = async (url, init) => {
    calls.push(url);
    if (url === '/api/voice/privacy') enabled = JSON.parse(init.body).action === 'enable';
    return new Response(JSON.stringify({ status: url === '/api/voice/privacy' || enabled ? 'ok' : 'disabled' }));
  };
  try {
    await run(calls);
  } finally {
    globalThis.fetch = saved.fetch;
    if (saved.storage) Object.defineProperty(globalThis, 'localStorage', saved.storage);
    else delete globalThis.localStorage;
  }
};

test('first use enables the backend, and later uses do not ask again', () =>
  withBackend(async (calls) => {
    assert.equal(voiceAllowed(), true);
    assert.equal((await transcribeAudio('QUJD')).status, 'ok');
    assert.equal((await transcribeAudio('QUJD')).status, 'ok');
    assert.deepEqual(calls, ['/api/voice/transcribe', '/api/voice/privacy', '/api/voice/transcribe', '/api/voice/transcribe']);
  }));

test('with the switch off, the backend is never enabled', () =>
  withBackend(async (calls) => {
    rememberVoiceAllowed(false);
    assert.equal((await transcribeAudio('QUJD')).status, 'disabled');
    assert.deepEqual(calls, ['/api/voice/transcribe']);
  }));
