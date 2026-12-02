// Referenced by vite.config.js's test.setupFiles — extends vitest's expect
// with jest-dom matchers (toBeVisible, toHaveTextContent, etc.).
import '@testing-library/jest-dom';

// @testing-library/react does NOT auto-unmount between tests under
// Vitest the way it does under Jest (its auto-cleanup detects Jest's
// global afterEach specifically) — without this, a later test's query
// can match a stale element left in the DOM by an earlier test's
// render(), and events fired on it silently do nothing.
import { afterEach } from 'vitest';
import { cleanup } from '@testing-library/react';

afterEach(() => {
  cleanup();
});
