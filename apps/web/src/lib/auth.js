import { createContext, useContext } from 'react';

export const AuthCtx = createContext(null);
/* { user, logout } — the signed-in account. */
export const useAuth = () => useContext(AuthCtx);
