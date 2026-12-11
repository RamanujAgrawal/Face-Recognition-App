import { LogIn, LogOut, ShieldCheck } from "lucide-react";
import { useAuth } from "../context/AuthContext";

export default function GoogleAuthControl() {
  const { user, isSignedIn, isOAuthConfigured, isSigningIn, signIn, signOut } = useAuth();

  if (isSignedIn) {
    return (
      <div className="flex items-center gap-2 rounded-full border border-emerald-500/30 bg-emerald-500/10 py-1 pl-1.5 pr-2.5 text-xs">
        {user?.picture ? (
          <img
            src={user.picture}
            alt={user.name}
            className="h-6 w-6 rounded-full object-cover"
            referrerPolicy="no-referrer"
          />
        ) : (
          <span className="flex h-6 w-6 items-center justify-center rounded-full bg-emerald-500/20 text-emerald-400">
            <ShieldCheck className="h-3.5 w-3.5" />
          </span>
        )}
        <div className="hidden max-w-[160px] truncate sm:block">
          <span className="font-medium text-emerald-700 dark:text-emerald-300">
            {user?.name || "Google Connected"}
          </span>
        </div>
        <button
          type="button"
          onClick={signOut}
          title="Disconnect Google account"
          className="ml-1 inline-flex items-center gap-1 rounded-full px-2 py-0.5 font-medium text-slate-600 transition hover:bg-slate-200/70 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-800 dark:hover:text-white"
        >
          <LogOut className="h-3 w-3" />
          <span>Disconnect</span>
        </button>
      </div>
    );
  }

  return (
    <button
      type="button"
      onClick={signIn}
      disabled={isSigningIn}
      title={
        isOAuthConfigured
          ? "Sign in with Google to access private or shared Drive folders"
          : "Configure VITE_GOOGLE_CLIENT_ID to enable private folder sign-in"
      }
      className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 shadow-sm transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
    >
      <LogIn className="h-3.5 w-3.5 text-indigo-500" />
      <span>{isSigningIn ? "Connecting..." : "Sign in with Google"}</span>
    </button>
  );
}
