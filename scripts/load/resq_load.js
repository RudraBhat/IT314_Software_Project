// k6 load test for the ResQ API: a disaster-day traffic mix of public readers, citizens and dispatchers.
// Run it with scripts/load/run_load_test.sh against the local stack only (it creates real records).
//
//   PROFILE      smoke | load | stress | spike | soak   (default smoke)
//   BASE_URL     API address                            (default http://127.0.0.1:18000)
//   STAFF_EMAIL, STAFF_PASSWORD, STAFF_TOTP_SECRET      dispatcher account created by the runner
//   SUMMARY      file to write the JSON summary to      (optional)
import http from 'k6/http';
import crypto from 'k6/crypto';
import { check, fail, sleep } from 'k6';
import { textSummary } from './summary.js';

const BASE_URL = __ENV.BASE_URL || 'http://127.0.0.1:18000';
const PROFILE = __ENV.PROFILE || 'smoke';
const CITIZENS = 20;

// Virtual users at each point of a profile, shared between the three kinds of user by SHARE.
const PROFILES = {
  smoke: [['5s', 10], ['25s', 10]],
  load: [['30s', 50], ['3m', 50], ['15s', 0]],
  stress: [['30s', 50], ['45s', 50], ['30s', 100], ['45s', 100], ['30s', 200], ['45s', 200],
    ['30s', 300], ['45s', 300], ['15s', 0]],
  spike: [['20s', 20], ['30s', 20], ['5s', 300], ['45s', 300], ['5s', 20], ['45s', 20], ['5s', 0]],
  soak: [['30s', 40], ['9m', 40], ['15s', 0]],
};
const SHARE = { publicReader: 0.7, citizen: 0.2, dispatcher: 0.1 };

if (!PROFILES[PROFILE]) {
  throw new Error(`Unknown PROFILE "${PROFILE}"`);
}

function scenario(exec) {
  return {
    executor: 'ramping-vus',
    exec,
    startVUs: 0,
    gracefulRampDown: '10s',
    stages: PROFILES[PROFILE].map(([duration, vus]) => ({
      duration,
      target: vus === 0 ? 0 : Math.max(1, Math.round(vus * SHARE[exec])),
    })),
  };
}

export const options = {
  scenarios: {
    publicReader: scenario('publicReader'),
    citizen: scenario('citizen'),
    dispatcher: scenario('dispatcher'),
  },
  // Service level objectives. They are judged on the smoke, load and soak profiles; stress and spike
  // are meant to pass them, to show where the service starts to degrade.
  thresholds: {
    http_req_failed: ['rate<0.01'],
    'http_req_duration{kind:public}': ['p(95)<800'],
    'http_req_duration{kind:citizen_read}': ['p(95)<800'],
    'http_req_duration{kind:citizen_write}': ['p(95)<1500'],
    'http_req_duration{kind:dispatcher}': ['p(95)<1500'],
    checks: ['rate>0.99'],
  },
  summaryTrendStats: ['avg', 'med', 'p(90)', 'p(95)', 'p(99)', 'max'],
};

const JSON_HEADERS = { 'Content-Type': 'application/json' };

function base32Decode(text) {
  const alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567';
  const bytes = [];
  let bits = 0;
  let value = 0;
  for (const char of text.replace(/[\s=]/g, '').toUpperCase()) {
    value = (value << 5) | alphabet.indexOf(char);
    bits += 5;
    if (bits >= 8) {
      bits -= 8;
      bytes.push((value >> bits) & 0xff);
    }
  }
  return new Uint8Array(bytes).buffer;
}

// RFC 6238 time-based one-time password (SHA-1, 30 seconds, 6 digits).
function totp(secret) {
  const message = new Uint8Array(8);
  let counter = Math.floor(Date.now() / 30000);
  for (let i = 7; i >= 0; i--) {
    message[i] = counter & 0xff;
    counter = Math.floor(counter / 256);
  }
  const digest = crypto.hmac('sha1', base32Decode(secret), message.buffer, 'hex');
  const offset = parseInt(digest.slice(-1), 16);
  const code = (parseInt(digest.slice(offset * 2, offset * 2 + 8), 16) & 0x7fffffff) % 1000000;
  return String(code).padStart(6, '0');
}

function post(path, body, params) {
  return http.post(`${BASE_URL}${path}`, JSON.stringify(body), params);
}

export function setup() {
  const setupParams = { headers: JSON_HEADERS, tags: { kind: 'setup' } };

  const login = post('/api/v1/auth/login',
    { email: __ENV.STAFF_EMAIL, password: __ENV.STAFF_PASSWORD }, setupParams);
  if (login.status !== 200) fail(`staff sign-in failed: ${login.status} ${login.body}`);
  const mfa = post('/api/v1/auth/mfa/verify',
    { mfa_token: login.json('mfa_token'), code: totp(__ENV.STAFF_TOTP_SECRET) }, setupParams);
  if (mfa.status !== 200) fail(`staff MFA failed: ${mfa.status} ${mfa.body}`);

  const run = Date.now();
  const citizens = [];
  for (let i = 0; i < CITIZENS; i++) {
    const res = post('/api/v1/auth/register',
      { email: `load.${run}.${i}@example.in`, password: 'Load-Test-Pass-2026!', full_name: 'Load Test' },
      setupParams);
    if (res.status !== 201) fail(`citizen registration failed: ${res.status} ${res.body}`);
    citizens.push(res.json('access_token'));
  }
  return { staff: mfa.json('access_token'), citizens };
}

function get(path, kind, name, token) {
  const headers = token ? { Authorization: `Bearer ${token}` } : {};
  const res = http.get(`${BASE_URL}${path}`, { headers, tags: { kind, name } });
  check(res, { [`${name} is 200`]: (r) => r.status === 200 });
  return res;
}

function pause() {
  sleep(1 + Math.random() * 2); // a person reads the page before the next request
}

// A member of the public watching the map during an event.
export function publicReader() {
  const roll = Math.random();
  if (roll < 0.45) get('/api/v1/public/incidents', 'public', 'public map');
  else if (roll < 0.55) get('/api/v1/public/incidents?district=Surat', 'public', 'public map by district');
  else if (roll < 0.75) get('/api/v1/public/alerts', 'public', 'public alerts');
  else if (roll < 0.90) get('/api/v1/public/shelters', 'public', 'public shelters');
  else get('/api/v1/public/updates', 'public', 'public updates');
  pause();
}

function randomUnit() {
  const bytes = new Uint8Array(crypto.randomBytes(4));
  const val = (bytes[0] | (bytes[1] << 8) | (bytes[2] << 16) | ((bytes[3] & 0x7f) << 24)) >>> 0;
  return val / 0x80000000;
}

// A signed-in citizen who mostly checks their reports and sometimes files one.
export function citizen(data) {
  const token = data.citizens[(__VU + __ITER) % data.citizens.length];
  const roll = Math.random();
  if (roll < 0.20) {
    const res = post('/api/v1/incidents', {
      scenario: 'urban_flooding',
      description: 'LOAD TEST: synthetic report of water logging near the main road.',
      reported_urgency: 'LOW',
      people_affected: 1,
      location_source: 'GPS',
      latitude: 23.0225 + randomUnit() * 0.02,
      longitude: 72.5714 + randomUnit() * 0.02,
    }, {
      headers: {
        ...JSON_HEADERS,
        Authorization: `Bearer ${token}`,
        'Idempotency-Key': `load-${__VU}-${__ITER}-${Date.now()}`,
      },
      tags: { kind: 'citizen_write', name: 'submit report' },
    });
    check(res, { 'submit report is 201': (r) => r.status === 201 });
  } else if (roll < 0.75) {
    get('/api/v1/me/incidents', 'citizen_read', 'my reports', token);
  } else {
    get('/api/v1/me/notifications', 'citizen_read', 'my notifications', token);
  }
  pause();
}

// A dispatcher refreshing the console.
export function dispatcher(data) {
  const roll = Math.random();
  if (roll < 0.35) get('/api/v1/dm/dashboard', 'dispatcher', 'dashboard', data.staff);
  else if (roll < 0.70) get('/api/v1/dm/incidents', 'dispatcher', 'incident queue', data.staff);
  else if (roll < 0.85) get('/api/v1/dm/resources', 'dispatcher', 'resources', data.staff);
  else get('/api/v1/dm/dispatches', 'dispatcher', 'dispatches', data.staff);
  pause();
}

export function handleSummary(data) {
  const out = { stdout: textSummary(data) };
  if (__ENV.SUMMARY) {
    delete data.setup_data; // holds access tokens
    out[__ENV.SUMMARY] = JSON.stringify({ profile: PROFILE, ...data }, null, 2);
  }
  return out;
}
