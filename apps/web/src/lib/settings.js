import { createContext, useContext } from 'react';

export const SettingsCtx = createContext(null);
/* { settings, save(patch), reload } — save updates the UI immediately and persists to the server. */
export const useSettings = () => useContext(SettingsCtx);
