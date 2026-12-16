// Block all unmocked network fetch calls during Vitest runs so tests never hit the live OptiPlex or speak on the S330.
globalThis.fetch = (async () => ({
  ok: false,
  status: 503,
  json: async () => ({}),
  text: async () => '',
})) as unknown as typeof fetch;
