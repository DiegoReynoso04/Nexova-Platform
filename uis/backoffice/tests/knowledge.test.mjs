// Base de conocimiento (/knowledge): normalizador, servicio con el cliente real y un transporte
// falso, y reducer y sesión del hook, sin montar React. Los textos y límites (lib/knowledge-format.ts)
// los prueba Jest en __tests__/utils/knowledge-format.test.ts.

import assert from 'node:assert/strict';
import { describe, test } from 'node:test';

import {
  INITIAL_KNOWLEDGE_STATE,
  canAsk,
  createKnowledgeSession,
  elapsedSeconds,
  knowledgeReducer,
} from '../hooks/use-knowledge-query.ts';
import { ApiAbortError, createApiClient } from '../lib/api-client.ts';
import { KNOWLEDGE_TIMEOUT_MS, QUESTION_MAX_LENGTH } from '../lib/knowledge-format.ts';
import { KnowledgeServiceError, createKnowledgeService } from '../services/knowledge.service.ts';
import { UnexpectedResponseError, normalizeKnowledgeAnswer } from '../services/normalizers.ts';
import { BASE_URL, LEAK, hangingFetch, jsonResponse, offlineFetch, recordingFetch, textResponse } from './support/http-fakes.mjs';

const tick = () => new Promise((resolve) => setImmediate(resolve));
const ANSWER = 'El programa de formación de 8 semanas parte de 6.200 USD.\n\nFuentes:\n- pricing-model › Formación';

function clientWith(fetchImpl) {
  return createApiClient({ fetch: fetchImpl, getBaseUrl: () => BASE_URL, getToken: () => 'test-token' });
}

function serviceWith(makeResponse, timeoutMs = 1_000) {
  const transport = recordingFetch(makeResponse);
  return { service: createKnowledgeService({ client: clientWith(transport.fetch), timeoutMs }), transport };
}

function expectUiError(expected) {
  return (error) => {
    assert.ok(error instanceof KnowledgeServiceError, `expected KnowledgeServiceError, got ${error?.name}`);
    assert.deepEqual(error.uiError, expected);
    assert.doesNotMatch(error.message, new RegExp(LEAK));
    return true;
  };
}

describe('normalizeKnowledgeAnswer', () => {
  test('lee solo answer', () => {
    assert.deepEqual(normalizeKnowledgeAnswer({ answer: ANSWER }), { answer: ANSWER });
    assert.deepEqual(normalizeKnowledgeAnswer({ answer: ANSWER, chunks: [{ text: LEAK }], score: 0.9 }), { answer: ANSWER });
  });

  test('rechaza una respuesta vacía o con otra forma, sin repetir valores', () => {
    for (const body of [{ answer: '' }, { answer: '   \n' }, { answer: 42 }, {}, null, [ANSWER], ANSWER]) {
      assert.throws(() => normalizeKnowledgeAnswer(body), (error) => {
        assert.ok(error instanceof UnexpectedResponseError);
        assert.doesNotMatch(error.message, /6\.200/);
        return true;
      });
    }
  });
});

describe('createKnowledgeService', () => {
  test('200: POST /knowledge/query con la pregunta sin espacios, token y su timeout', async () => {
    const { service, transport } = serviceWith(() => jsonResponse(200, { answer: ANSWER }));
    assert.equal(await service.askKnowledgeBase('  ¿Cuánto cuesta?\n'), ANSWER);
    assert.equal(transport.calls.length, 1);
    const [{ url, init }] = transport.calls;
    assert.equal(url, `${BASE_URL}/knowledge/query`);
    assert.equal(init.method, 'POST');
    assert.equal(init.headers.Authorization, 'Bearer test-token');
    assert.equal(init.headers['Content-Type'], 'application/json');
    assert.deepEqual(JSON.parse(init.body), { question: '¿Cuánto cuesta?' });
  });

  test('el timeout por defecto cubre el peor caso de la API (≈ 23 s) y no es eterno', () => {
    assert.ok(KNOWLEDGE_TIMEOUT_MS >= 25_000 && KNOWLEDGE_TIMEOUT_MS <= 60_000);
  });

  test('una pregunta vacía o demasiado larga no sale del navegador', async () => {
    const { service, transport } = serviceWith(() => jsonResponse(200, { answer: ANSWER }));
    for (const question of ['', '   \n\t', 'a'.repeat(QUESTION_MAX_LENGTH + 1)]) {
      await assert.rejects(service.askKnowledgeBase(question), expectUiError({ kind: 'question_invalid' }));
    }
    assert.equal(transport.calls.length, 0);
    assert.equal(await service.askKnowledgeBase('a'.repeat(QUESTION_MAX_LENGTH)), ANSWER);
  });

  test('cada 503 de la API por su code; sin code conocido, unavailable', async () => {
    const cases = {
      knowledge_not_configured: 'not_configured',
      knowledge_rate_limited: 'rate_limited',
      knowledge_timeout: 'assistant_timeout',
      knowledge_unavailable: 'unavailable',
      knowledge_generation_failed: 'generation_failed',
      otro_codigo: 'unavailable',
    };
    for (const [code, kind] of Object.entries(cases)) {
      const { service } = serviceWith(() => jsonResponse(503, { detail: `texto de la API ${LEAK}`, code }));
      await assert.rejects(service.askKnowledgeBase('¿Cuánto cuesta?'), expectUiError({ kind }));
    }
    const { service } = serviceWith(() => textResponse(503, `Service Unavailable ${LEAK}`));
    await assert.rejects(service.askKnowledgeBase('¿Cuánto cuesta?'), expectUiError({ kind: 'unavailable' }));
  });

  test('422, 500, 404, 200 vacío y no JSON', async () => {
    const cases = [
      [() => jsonResponse(422, { detail: [{ loc: ['body', 'question'], msg: 'x', type: 'string_too_short' }], code: 'validation_error' }), 'question_invalid'],
      [() => jsonResponse(500, { detail: 'internal server error', code: 'internal_server_error' }), 'server_error'],
      [() => jsonResponse(404, { detail: 'Not Found', code: 'not_found' }), 'unexpected_response'],
      [() => jsonResponse(200, { answer: '' }), 'unexpected_response'],
      [() => textResponse(200, ANSWER), 'unexpected_response'],
    ];
    for (const [makeResponse, kind] of cases) {
      const { service } = serviceWith(makeResponse);
      await assert.rejects(service.askKnowledgeBase('¿Cuánto cuesta?'), expectUiError({ kind }));
    }
  });

  test('401: sesión caducada (el cliente ya borró el token)', async () => {
    let cleared = 0;
    const client = createApiClient({
      fetch: async () => jsonResponse(401, { detail: 'could not validate credentials', code: 'not_authenticated' }),
      getBaseUrl: () => BASE_URL,
      getToken: () => 'test-token',
      onUnauthorized: () => (cleared += 1),
    });
    await assert.rejects(createKnowledgeService({ client }).askKnowledgeBase('¿Cuánto cuesta?'), expectUiError({ kind: 'session_expired' }));
    assert.equal(cleared, 1);
  });

  test('red, timeout, configuración y cancelación', async () => {
    const offline = createKnowledgeService({ client: clientWith(offlineFetch()), timeoutMs: 1_000 });
    await assert.rejects(offline.askKnowledgeBase('¿Cuánto cuesta?'), expectUiError({ kind: 'network' }));
    const hanging = createKnowledgeService({ client: clientWith(hangingFetch()), timeoutMs: 5 });
    await assert.rejects(hanging.askKnowledgeBase('¿Cuánto cuesta?'), expectUiError({ kind: 'timeout' }));
    const unconfigured = createKnowledgeService({
      client: createApiClient({ fetch: hangingFetch(), getBaseUrl: () => undefined, getToken: () => 't' }),
    });
    await assert.rejects(unconfigured.askKnowledgeBase('¿Cuánto cuesta?'), expectUiError({ kind: 'config' }));
    const controller = new AbortController();
    const cancellable = createKnowledgeService({ client: clientWith(hangingFetch()), timeoutMs: 1_000 });
    const pending = cancellable.askKnowledgeBase('¿Cuánto cuesta?', { signal: controller.signal });
    controller.abort();
    await assert.rejects(pending, ApiAbortError);
  });
});

describe('knowledgeReducer', () => {
  test('recorre borrador → carga → respuesta, y una pregunta nueva retira la anterior', () => {
    let state = knowledgeReducer(INITIAL_KNOWLEDGE_STATE, { type: 'draft_changed', draft: '¿Cuánto cuesta?' });
    assert.equal(canAsk(state), true);
    state = knowledgeReducer(state, { type: 'ask_started', question: '¿Cuánto cuesta?', startedAt: 1_000 });
    assert.equal(state.status, 'loading');
    assert.equal(canAsk(state), false);
    state = knowledgeReducer(state, { type: 'ask_succeeded', answer: ANSWER });
    assert.deepEqual(
      { status: state.status, answer: state.answer, askedQuestion: state.askedQuestion, startedAt: state.startedAt },
      { status: 'success', answer: ANSWER, askedQuestion: '¿Cuánto cuesta?', startedAt: null }
    );
    state = knowledgeReducer(state, { type: 'ask_started', question: '¿Y la terna?', startedAt: 2_000 });
    assert.equal(state.answer, null);
    state = knowledgeReducer(state, { type: 'ask_failed', error: { kind: 'unavailable' } });
    assert.deepEqual(state.error, { kind: 'unavailable' });
    assert.equal(state.askedQuestion, '¿Y la terna?');
    assert.equal(state.draft, '¿Cuánto cuesta?');
  });

  test('canAsk: ni vacía, ni solo espacios, ni demasiado larga', () => {
    for (const draft of ['', '  \n ', 'a'.repeat(QUESTION_MAX_LENGTH + 1)]) {
      assert.equal(canAsk({ ...INITIAL_KNOWLEDGE_STATE, draft }), false, JSON.stringify(draft.slice(0, 5)));
    }
  });

  test('elapsedSeconds cuenta desde el envío y nunca es negativo', () => {
    const loading = { ...INITIAL_KNOWLEDGE_STATE, status: 'loading', startedAt: 10_000 };
    assert.equal(elapsedSeconds(loading, 17_900), 7);
    assert.equal(elapsedSeconds(loading, 9_000), 0);
    assert.equal(elapsedSeconds(INITIAL_KNOWLEDGE_STATE, 50_000), 0);
  });
});

describe('createKnowledgeSession', () => {
  function deferred() {
    let resolve;
    let reject;
    const promise = new Promise((res, rej) => {
      resolve = res;
      reject = rej;
    });
    return { promise, resolve, reject };
  }

  function sessionWith(askKnowledgeBase) {
    const actions = [];
    const session = createKnowledgeSession((action) => actions.push(action), { askKnowledgeBase, now: () => 5_000 });
    session.activate();
    return { session, actions };
  }

  test('una pregunta: started con la pregunta sin espacios y succeeded', async () => {
    const calls = [];
    const { session, actions } = sessionWith(async (question, options) => {
      calls.push({ question, aborted: options.signal.aborted });
      return ANSWER;
    });
    await session.ask('  ¿Cuánto cuesta?  ');
    assert.deepEqual(actions, [
      { type: 'ask_started', question: '¿Cuánto cuesta?', startedAt: 5_000 },
      { type: 'ask_succeeded', answer: ANSWER },
    ]);
    assert.equal(calls.length, 1);
  });

  test('una pregunta inválida no llama al servicio', async () => {
    let called = 0;
    const { session, actions } = sessionWith(async () => {
      called += 1;
      return ANSWER;
    });
    await session.ask('   ');
    assert.equal(called, 0);
    assert.deepEqual(actions, []);
  });

  test('preguntar de nuevo aborta la anterior y descarta su respuesta tardía', async () => {
    const first = deferred();
    const signals = [];
    let call = 0;
    const { session, actions } = sessionWith((question, options) => {
      signals.push(options.signal);
      call += 1;
      return call === 1 ? first.promise : Promise.resolve('segunda');
    });
    const pending = session.ask('primera');
    await session.ask('segunda');
    assert.equal(signals[0].aborted, true);
    first.resolve('primera tardía');
    await pending;
    assert.deepEqual(
      actions.filter((action) => action.type === 'ask_succeeded'),
      [{ type: 'ask_succeeded', answer: 'segunda' }]
    );
  });

  test('cancelar aborta, vuelve a idle y descarta el resultado', async () => {
    const first = deferred();
    let signal;
    const { session, actions } = sessionWith((question, options) => {
      signal = options.signal;
      return first.promise;
    });
    const pending = session.ask('¿Cuánto cuesta?');
    session.cancel();
    assert.equal(signal.aborted, true);
    first.reject(new ApiAbortError());
    await pending;
    assert.deepEqual(actions.map((action) => action.type), ['ask_started', 'ask_cancelled']);
  });

  test('un error del servicio llega tipado; otro error, como respuesta inesperada', async () => {
    const { session, actions } = sessionWith(async () => {
      throw new KnowledgeServiceError({ kind: 'rate_limited' });
    });
    await session.ask('¿Cuánto cuesta?');
    assert.deepEqual(actions.at(-1), { type: 'ask_failed', error: { kind: 'rate_limited' } });
    const other = sessionWith(async () => {
      throw new TypeError(LEAK);
    });
    await other.session.ask('¿Cuánto cuesta?');
    assert.deepEqual(other.actions.at(-1), { type: 'ask_failed', error: { kind: 'unexpected_response' } });
  });

  test('al salir de la página (dispose) se aborta y no se despacha nada más', async () => {
    const first = deferred();
    let signal;
    const { session, actions } = sessionWith((question, options) => {
      signal = options.signal;
      return first.promise;
    });
    const pending = session.ask('¿Cuánto cuesta?');
    session.dispose();
    assert.equal(signal.aborted, true);
    first.resolve(ANSWER);
    await pending;
    await tick();
    assert.deepEqual(actions.map((action) => action.type), ['ask_started']);
    await session.ask('otra');
    assert.equal(actions.length, 1);
  });
});
