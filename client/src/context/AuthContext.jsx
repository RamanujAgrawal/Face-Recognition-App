import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { googleLogout, useGoogleLogin } from "@react-oauth/google";

const AuthContext = createContext(null);

export const GOOGLE_CLIENT_ID = (import.meta.env.VITE_GOOGLE_CLIENT_ID || "").trim();
export const IS_OAUTH_CONFIGURED = Boolean(
  GOOGLE_CLIENT_ID && !GOOGLE_CLIENT_ID.includes("your_google_oauth_client_id")
);

export function AuthProvider({ children }) {
  const [accessToken, setAccessToken] = useState(null);
  const [expiresAt, setExpiresAt] = useState(null);
  const [user, setUser] = useState(null);
  const [isSigningIn, setIsSigningIn] = useState(false);
  const [authError, setAuthError] = useState(null);

  const clearAuth = useCallback(() => {
    setAccessToken(null);
    setExpiresAt(null);
    setUser(null);
  }, []);

  const signOut = useCallback(() => {
    googleLogout();
    clearAuth();
    setAuthError(null);
  }, [clearAuth]);

  // Auto-expire client state when the 1-hour Google GIS token elapses
  useEffect(() => {
    if (!expiresAt) return undefined;
    const msRemaining = expiresAt - Date.now();
    if (msRemaining <= 0) {
      clearAuth();
      return undefined;
    }
    const timer = setTimeout(() => {
      clearAuth();
    }, msRemaining);
    return () => clearTimeout(timer);
  }, [expiresAt, clearAuth]);

  const login = useGoogleLogin({
    scope: "https://www.googleapis.com/auth/drive.readonly openid email profile",
    onSuccess: async (tokenResponse) => {
      try {
        const token = tokenResponse.access_token;
        const expiresIn = Number(tokenResponse.expires_in || 3600);
        setAccessToken(token);
        setExpiresAt(Date.now() + expiresIn * 1000);
        setAuthError(null);

        const profileRes = await fetch("https://www.googleapis.com/oauth2/v3/userinfo", {
          headers: { Authorization: `Bearer ${token}` },
        });
        if (profileRes.ok) {
          const profile = await profileRes.json();
          setUser({
            name: profile.name || profile.email || "Google Account",
            email: profile.email || "",
            picture: profile.picture || "",
          });
        } else {
          setUser({ name: "Signed in with Google", email: "", picture: "" });
        }
      } catch {
        setUser({ name: "Signed in with Google", email: "", picture: "" });
      } finally {
        setIsSigningIn(false);
      }
    },
    onError: () => {
      setIsSigningIn(false);
      setAuthError("Google sign-in was cancelled or blocked. Try again to access private folders.");
    },
    onNonOAuthError: () => {
      setIsSigningIn(false);
      setAuthError("Sign-in popup could not open. Allow popups for this site and try again.");
    },
  });

  const signIn = useCallback(() => {
    if (!IS_OAUTH_CONFIGURED) {
      setAuthError(
        "Google OAuth Client ID is not configured (VITE_GOOGLE_CLIENT_ID). Guest mode works for public folders."
      );
      return;
    }
    setAuthError(null);
    setIsSigningIn(true);
    login();
  }, [login]);

  const getValidToken = useCallback(() => {
    if (!accessToken) return null;
    if (expiresAt && Date.now() >= expiresAt - 5000) {
      clearAuth();
      return null;
    }
    return accessToken;
  }, [accessToken, expiresAt, clearAuth]);

  return (
    <AuthContext.Provider
      value={{
        user,
        accessToken,
        isSignedIn: Boolean(accessToken),
        isOAuthConfigured: IS_OAUTH_CONFIGURED,
        isSigningIn,
        authError,
        signIn,
        signOut,
        clearAuth,
        getValidToken,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
