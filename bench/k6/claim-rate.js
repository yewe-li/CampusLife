import http from 'k6/http';
import exec from 'k6/execution';
import { SharedArray } from 'k6/data';
import { Counter, Trend } from 'k6/metrics';

// 从 bench/.tokens/tokens.json 读取预登录令牌（下标 k 对应账号 k + 1）
const tokens = new SharedArray('bench_tokens', () =>
  JSON.parse(open('../.tokens/tokens.json'))
);

const BASE_URL = __ENV.BENCH_BASE_URL || 'http://127.0.0.1:18080';
const RATE = Number(__ENV.BENCH_RATE || 100);
const DURATION_S = Number(__ENV.BENCH_DURATION_S || 30);
const MODE = (__ENV.BENCH_MODE || 'hot').toLowerCase(); // hot: 单张热点券 1001；spread: 分散券 2001..2050
const PHASE = __ENV.BENCH_PHASE || 'measure';

const claimSuccess = new Counter('claim_success');
const claimSoldOut = new Counter('claim_sold_out');
const claimAlreadyClaimed = new Counter('claim_already_claimed');
const claimLatencySuccess = new Trend('claim_latency_success', true);
const claimLatencySoldOut = new Trend('claim_latency_sold_out', true);

// 409（售罄 / 重复领取）属于正常业务分支，不计入 HTTP 失败率
http.setResponseCallback(http.expectedStatuses(200, 409));

export const options = {
  summaryTrendStats: ['avg', 'min', 'med', 'p(90)', 'p(95)', 'p(99)', 'max'],
  scenarios: {
    claim: {
      executor: 'constant-arrival-rate',
      rate: RATE,
      timeUnit: '1s',
      duration: `${DURATION_S}s`,
      preAllocatedVUs: Math.min(Math.max(RATE, 32), 512),
      maxVUs: Math.min(Math.max(RATE * 2, 128), 2048),
    },
  },
  thresholds: PHASE === 'measure'
    ? {
        http_req_failed: ['rate<=0.001'],
        http_req_duration: ['p(99)<=200'],
      }
    : {},
};

export default function () {
  const index = exec.scenario.iterationInTest;
  if (index >= tokens.length) {
    exec.test.abort(`tokens.json 账号不足：需要下标 ${index}，当前仅 ${tokens.length} 个`);
  }

  const voucherId = MODE === 'spread' ? 2001 + (index % 50) : 1001;
  const response = http.post(`${BASE_URL}/api/vouchers/${voucherId}/claims`, null, {
    headers: {
      Authorization: `Bearer ${tokens[index]}`,
    },
    tags: {
      name: 'POST /api/vouchers/:id/claims',
      mode: MODE,
    },
    timeout: '10s',
  });

  let code = '';
  try {
    code = response.json('code') || '';
  } catch {
    return;
  }

  if (code === 'OK') {
    claimSuccess.add(1);
    claimLatencySuccess.add(response.timings.duration);
  } else if (code === 'SOLD_OUT') {
    claimSoldOut.add(1);
    claimLatencySoldOut.add(response.timings.duration);
  } else if (code === 'ALREADY_CLAIMED') {
    claimAlreadyClaimed.add(1);
  }
}

function formatSummary(data) {
  const m = data.metrics || {};
  const count = (name) => (m[name]?.values?.count ?? 0);
  const rate = (name) => (m[name]?.values?.rate ?? 0);
  const dur = m.http_req_duration?.values || {};
  return [
    `[k6 ${PHASE}/${MODE}] reqs=${count('http_reqs')} (${rate('http_reqs').toFixed(1)} rps)`,
    `  ok=${count('claim_success')} sold_out=${count('claim_sold_out')} already=${count('claim_already_claimed')} failed_rate=${rate('http_req_failed').toFixed(4)}`,
    `  latency_ms: med=${(dur.med ?? 0).toFixed(2)} p95=${(dur['p(95)'] ?? 0).toFixed(2)} p99=${(dur['p(99)'] ?? 0).toFixed(2)} max=${(dur.max ?? 0).toFixed(2)}`,
    '',
  ].join('\n');
}

export function handleSummary(data) {
  const outputs = {
    stdout: formatSummary(data),
  };
  if (__ENV.BENCH_OUT) {
    outputs[`${__ENV.BENCH_OUT}/k6-summary.json`] = JSON.stringify(data, null, 2);
  }
  return outputs;
}
