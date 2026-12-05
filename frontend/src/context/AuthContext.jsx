import React, { createContext, useContext, useState, useEffect } from 'react';
import { authServices } from '../services/authServices';

const AuthContext = createContext();

export const DEMO_ACCOUNT_USERNAMES = ['admin_demo', 'member_demo', 'viewer_demo'];

export function isDemoAccountUser(user) {
  const id = (user?.user_id || user?.id || user?.username || '').toLowerCase();
  return DEMO_ACCOUNT_USERNAMES.includes(id);
}

function normalizeUser(user) {
  if (!user) return null;
  const userId = user.user_id || user.id || user.username || '';
  const name = user.name || user.first_name || userId;
  const surgeUid = user.surge_uid || user.surgeUid || '';
  if (!userId && !name) return null;
  return {
    user_id: userId,
    username: userId,
    surge_uid: surgeUid,
    name,
  };
}

function readStoredUser(storageKey) {
  const saved = localStorage.getItem(storageKey);
  if (!saved) return null;
  try {
    return normalizeUser(JSON.parse(saved));
  } catch (e) {
    console.error(`[AuthContext] Failed to parse ${storageKey} from localStorage:`, e);
    return null;
  }
}

export function AuthProvider({ children }) {
  const [currentUser, setCurrentUser] = useState(() => readStoredUser('surge_session'));
  const [primaryUser, setPrimaryUser] = useState(() => {
    const storedPrimary = readStoredUser('surge_primary_user');
    if (storedPrimary && !isDemoAccountUser(storedPrimary)) {
      return storedPrimary;
    }
    const storedCurrent = readStoredUser('surge_session');
    if (storedCurrent && !isDemoAccountUser(storedCurrent)) {
      return storedCurrent;
    }
    return null;
  });
  const [loading, setLoading] = useState(false);

  // Sync authoritative user identity (including immutable surge_uid) from backend session
  useEffect(() => {
    if (!currentUser) return;
    let cancelled = false;

    const syncSession = async () => {
      try {
        const res = await authServices.me();
        if (cancelled) return;
        if (res.data?.authenticated && res.data?.user) {
          const serverUser = normalizeUser(res.data.user);
          if (serverUser) {
            setCurrentUser(serverUser);
            localStorage.setItem('surge_session', JSON.stringify(serverUser));
            const firstName = serverUser.name ? serverUser.name.split(' ')[0] : '';
            if (firstName) {
              localStorage.setItem('firstName', firstName);
            }
          }

          const serverPrimary = normalizeUser(res.data.primary_owner);
          const resolvedPrimary =
            (serverPrimary && !isDemoAccountUser(serverPrimary) ? serverPrimary : null) ||
            (serverUser && !isDemoAccountUser(serverUser) ? serverUser : null);

          if (resolvedPrimary) {
            setPrimaryUser(resolvedPrimary);
            localStorage.setItem('surge_primary_user', JSON.stringify(resolvedPrimary));
          }
        }
      } catch (err) {
        console.debug('[AuthContext] Session sync skipped:', err?.response?.status || err?.message);
      }
    };

    syncSession();
    return () => {
      cancelled = true;
    };
  }, []);

  const login = (user, options = {}) => {
    const sessionUser = normalizeUser(user);
    if (!sessionUser) return;

    setCurrentUser(sessionUser);
    localStorage.setItem('surge_session', JSON.stringify(sessionUser));

    const firstName = sessionUser.name ? sessionUser.name.split(' ')[0] : '';
    if (firstName) {
      localStorage.setItem('firstName', firstName);
    } else {
      localStorage.removeItem('firstName');
    }

    const explicitPrimary = normalizeUser(options?.primaryOwner);
    if (explicitPrimary && !isDemoAccountUser(explicitPrimary)) {
      setPrimaryUser(explicitPrimary);
      localStorage.setItem('surge_primary_user', JSON.stringify(explicitPrimary));
    } else if (!isDemoAccountUser(sessionUser)) {
      setPrimaryUser(sessionUser);
      localStorage.setItem('surge_primary_user', JSON.stringify(sessionUser));
    } else if (!primaryUser && currentUser && !isDemoAccountUser(currentUser)) {
      setPrimaryUser(currentUser);
      localStorage.setItem('surge_primary_user', JSON.stringify(currentUser));
    }
  };

  const logout = async () => {
    setCurrentUser(null);
    setPrimaryUser(null);
    localStorage.removeItem('surge_session');
    localStorage.removeItem('surge_primary_user');
    localStorage.removeItem('firstName');
    localStorage.removeItem('surge_active_workspace_id');
    try {
      await authServices.logout();
    } catch (err) {
      console.warn('[AuthContext] Server logout request failed:', err);
    }
  };

  const isAuthenticated = !!currentUser;

  return (
    <AuthContext.Provider value={{ currentUser, primaryUser, isAuthenticated, loading, login, logout }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
}
