/**
 * Which way the app talks to its back end.
 *
 * - Desktop/web: the Python server behind /api (unchanged).
 * - Local: the whole back end runs inside the page (packages/local-api), with
 *   SQLite in a worker and files in the device's private storage. Used by the
 *   Android/iOS app (always) and by `npm run dev:mobile` in a desktop browser.
 */
import { Capacitor } from '@capacitor/core';

export const NATIVE = Capacitor.isNativePlatform();
export const PLATFORM = Capacitor.getPlatform(); // 'android' | 'ios' | 'web'
export const LOCAL = NATIVE || import.meta.env.VITE_PARLEY_LOCAL === '1';
