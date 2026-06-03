import express from 'express';
import { execSync } from 'child_process';
import { Readable } from 'stream';

const app = express();
app.use(express.json());

const AGENT_URL = process.env.AGENT_URL || '';

function getToken() {
  return execSync(
    'az account get-access-token --resource https://ai.azure.com --query accessToken -o tsv',
    { encoding: 'utf-8', timeout: 15_000 },
  ).trim();
}

app.post('/api/agent', async (req, res) => {
  try {
    const token = getToken();
    const { input, history = [], stream = true } = req.body;

    console.log(`→ ${input.slice(0, 80)}${input.length > 80 ? '…' : ''}`);
    if (history.length > 0) {
      console.log(`  (${history.length} history messages)`);
    }

    // Build Responses API input: multi-turn array if history exists
    const apiInput = history.length > 0
      ? [
          ...history.map(h => ({ type: 'message', role: h.role, content: h.content })),
          { type: 'message', role: 'user', content: input },
        ]
      : input;

    const upstream = await fetch(AGENT_URL, {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({ input: apiInput, stream, store: true }),
    });

    if (!upstream.ok) {
      const text = await upstream.text();
      console.error(`  ✗ ${upstream.status}: ${text.slice(0, 200)}`);
      res.status(upstream.status).send(text);
      return;
    }

    if (stream && upstream.body) {
      res.setHeader('Content-Type', 'text/event-stream');
      res.setHeader('Cache-Control', 'no-cache');
      res.setHeader('Connection', 'keep-alive');
      Readable.fromWeb(upstream.body).pipe(res);
    } else {
      const data = await upstream.json();
      console.log('  ✓ response received');
      res.json(data);
    }
  } catch (err) {
    console.error('Proxy error:', err.message);
    if (!res.headersSent) {
      res.status(500).json({ error: err.message });
    }
  }
});

const PORT = 3001;
app.listen(PORT, () => {
  console.log(`Auth proxy running on http://localhost:${PORT}`);
});
