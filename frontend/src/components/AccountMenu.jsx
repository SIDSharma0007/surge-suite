import React, { useState, useRef, useEffect } from 'react';
import {
  User,
  ShieldCheck,
  Sparkles,
  Eye,
  LogOut,
  Check,
  Copy,
  Settings,
  Users,
  KeyRound,
} from 'lucide-react';
import { useAuth, isDemoAccountUser } from '../context/AuthContext';
import { isDemoAccountsEnabled, hasWorkspacePermission } from '../utils/rbac';
import api from '../services/api';

const DEMO_ROLE_ACCOUNTS = [
  {
    key: 'admin_demo',
    role: 'admin',
    label: 'Admin User',
    subLabel: 'admin_demo • Review & Operations',
    username: 'admin_demo',
    icon: ShieldCheck,
    color: '#3b82f6',
  },
  {
    key: 'member_demo',
    role: 'member',
    label: 'Member User',
    subLabel: 'member_demo • Tasks & Requests',
    username: 'member_demo',
    icon: User,
    color: '#10b981',
  },
  {
    key: 'viewer_demo',
    role: 'viewer',
    label: 'Viewer User',
    subLabel: 'viewer_demo • Read-Only Access',
    username: 'viewer_demo',
    icon: Eye,
    color: '#64748b',
  },
];

const ROLE_COLORS = {
  OWNER: '#8b5cf6',
  ADMIN: '#3b82f6',
  MEMBER: '#10b981',
  VIEWER: '#64748b',
};

function getInitials(name, fallbackId) {
  const trimmed = (name || '').trim();
  if (trimmed) {
    const parts = trimmed.split(/\s+/).filter(Boolean);
    if (parts.length >= 2) {
      return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
    }
    return trimmed.substring(0, 2).toUpperCase();
  }
  const fallback = (fallbackId || '').trim();
  return fallback ? fallback.substring(0, 2).toUpperCase() : '?';
}

export default function AccountMenu({
  activeWorkspace = null,
  onNavigateTab = null,
  onAccountSwitched = null,
  onLogout = null,
}) {
  const [open, setOpen] = useState(false);
  const [copiedUid, setCopiedUid] = useState(false);
  const [switching, setSwitching] = useState(false);
  const { currentUser, primaryUser, login, logout } = useAuth();
  const menuRef = useRef(null);

  const demoModeEnabled = isDemoAccountsEnabled();

  useEffect(() => {
    const handleClickOutside = (event) => {
      if (menuRef.current && !menuRef.current.contains(event.target)) {
        setOpen(false);
      }
    };
    if (open) {
      document.addEventListener('mousedown', handleClickOutside);
    }
    return () => {
      document.removeEventListener('mousedown', handleClickOutside);
    };
  }, [open]);

  const currentUserId = currentUser?.user_id || currentUser?.username || '';
  const currentSurgeUid = currentUser?.surge_uid || '';
  const currentDisplayName = currentUser?.name || currentSurgeUid || currentUserId;
  const initials = getInitials(currentDisplayName, currentSurgeUid || currentUserId);

  const activeRole = activeWorkspace?.role ? String(activeWorkspace.role).toUpperCase() : null;
  const roleColor = ROLE_COLORS[activeRole] || 'var(--text-primary)';
  const canOpenSettings = hasWorkspacePermission(activeWorkspace, 'workspace.settings.view');
  const canManageMembers = hasWorkspacePermission(activeWorkspace, 'workspace.members.manage');

  const handleCopySurgeUid = async () => {
    if (!currentSurgeUid) return;
    try {
      await navigator.clipboard.writeText(currentSurgeUid);
      setCopiedUid(true);
      setTimeout(() => setCopiedUid(false), 2000);
    } catch {
      const textarea = document.createElement('textarea');
      textarea.value = currentSurgeUid;
      document.body.appendChild(textarea);
      textarea.select();
      document.execCommand('copy');
      document.body.removeChild(textarea);
      setCopiedUid(true);
      setTimeout(() => setCopiedUid(false), 2000);
    }
  };

  // Optional dev-only account switcher (strictly disabled in production)
  const ownerIdentity =
    currentUser && !isDemoAccountUser(currentUser) ? currentUser : primaryUser;
  const ownerUsername = ownerIdentity?.user_id || ownerIdentity?.username || '';
  const ownerDisplayName = ownerIdentity?.name || ownerUsername;

  const devDemoAccounts = demoModeEnabled
    ? [
        ...(ownerIdentity && ownerDisplayName
          ? [
              {
                key: 'primary_owner',
                role: 'owner',
                label: ownerDisplayName,
                subLabel: 'Primary Workspace Owner',
                username: ownerUsername,
                icon: Sparkles,
                color: '#8b5cf6',
              },
            ]
          : []),
        ...DEMO_ROLE_ACCOUNTS,
      ]
    : [];

  const handleSwitchAccount = async (account) => {
    if (!demoModeEnabled || switching) return;
    setSwitching(true);
    try {
      const payload = { role: account.role };
      if (account.username) payload.username = account.username;
      const res = await api.post('/auth/dev-login/', payload);
      if (res.data && res.data.user) {
        login(res.data.user, {
          primaryOwner:
            res.data.primary_owner ||
            (account.role === 'owner' ? res.data.user : primaryUser),
        });
        setOpen(false);
        if (onAccountSwitched) {
          await onAccountSwitched(res.data.user);
        }
        window.location.reload();
      }
    } catch (err) {
      console.error('Error switching account:', err);
    } finally {
      setSwitching(false);
    }
  };

  const handleUserLogout = async () => {
    setOpen(false);
    try {
      if (onLogout) {
        await onLogout();
      } else {
        await logout();
        window.location.href = '/login';
      }
    } catch (err) {
      console.error('Logout error:', err);
      window.location.href = '/login';
    }
  };

  const RoleIcon =
    activeRole === 'OWNER'
      ? Sparkles
      : activeRole === 'ADMIN'
      ? ShieldCheck
      : activeRole === 'VIEWER'
      ? Eye
      : User;

  return (
    <div style={styles.container} ref={menuRef}>
      {/* Circular Profile Avatar Button */}
      <button
        type="button"
        onClick={() => setOpen(!open)}
        style={{
          ...styles.avatarBtn,
          borderColor: open ? 'var(--text-primary)' : 'var(--border-medium)',
        }}
        title={`Signed in as ${currentDisplayName}${currentSurgeUid ? ` (${currentSurgeUid})` : ''}`}
        aria-label="Open account profile menu"
      >
        <span style={styles.avatarText}>{initials}</span>
      </button>

      {/* Dropdown Menu */}
      {open && (
        <div style={styles.dropdown} role="menu">
          {/* Authenticated User Profile Header */}
          <div style={styles.profileHeader}>
            <div
              style={{
                ...styles.headerAvatar,
                backgroundColor: activeRole ? `${roleColor}22` : 'var(--bg-hover)',
                color: roleColor,
              }}
            >
              {initials}
            </div>
            <div style={styles.headerInfo}>
              <span style={styles.headerName}>{currentDisplayName}</span>
              {activeWorkspace && activeRole ? (
                <div style={styles.rolePillRow}>
                  <span
                    style={{
                      ...styles.rolePill,
                      backgroundColor: `${roleColor}18`,
                      color: roleColor,
                      borderColor: `${roleColor}40`,
                    }}
                  >
                    <RoleIcon size={10} />
                    <span>{activeRole}</span>
                  </span>
                  <span style={styles.workspaceNameText} title={activeWorkspace.name}>
                    {activeWorkspace.name}
                  </span>
                </div>
              ) : (
                <span style={styles.headerSubtext}>No active workspace selected</span>
              )}
            </div>
          </div>

          <div style={styles.divider} />

          {/* Dedicated YOUR SURGE ID Section */}
          <div style={styles.surgeIdCard}>
            <div style={styles.surgeIdHeader}>
              <KeyRound size={11} style={{ color: 'var(--text-muted)' }} />
              <span style={styles.sectionTitle}>YOUR SURGE ID</span>
            </div>
            <div style={styles.surgeIdRow}>
              <code style={styles.surgeIdCode} data-testid="user-surge-uid">
                {currentSurgeUid || 'Pending sync...'}
              </code>
              <button
                type="button"
                onClick={handleCopySurgeUid}
                disabled={!currentSurgeUid}
                style={{
                  ...styles.copyBtn,
                  color: copiedUid ? 'var(--status-success, #10b981)' : 'var(--text-primary)',
                  borderColor: copiedUid ? 'rgba(16, 185, 129, 0.4)' : 'var(--border-medium)',
                }}
                title="Copy your Surge UID to share with workspace owners"
              >
                {copiedUid ? (
                  <>
                    <Check size={12} />
                    <span>Copied</span>
                  </>
                ) : (
                  <>
                    <Copy size={12} />
                    <span>Copy</span>
                  </>
                )}
              </button>
            </div>
            <p style={styles.surgeIdHint}>
              Share this ID with a workspace owner to be invited with a role.
            </p>
          </div>

          {/* Account & Workspace Actions */}
          {(canOpenSettings || canManageMembers) && onNavigateTab && (
            <>
              <div style={styles.divider} />
              <div style={styles.actionList}>
                {canManageMembers && (
                  <button
                    type="button"
                    onClick={() => {
                      onNavigateTab('Members');
                      setOpen(false);
                    }}
                    style={styles.menuActionBtn}
                  >
                    <Users size={14} style={{ color: 'var(--text-secondary)' }} />
                    <span>Workspace Members & Roles</span>
                  </button>
                )}
                {canOpenSettings && (
                  <button
                    type="button"
                    onClick={() => {
                      onNavigateTab('Settings');
                      setOpen(false);
                    }}
                    style={styles.menuActionBtn}
                  >
                    <Settings size={14} style={{ color: 'var(--text-secondary)' }} />
                    <span>Workspace Settings</span>
                  </button>
                )}
              </div>
            </>
          )}

          {/* Development-only Demo Account Switcher (hidden in production) */}
          {demoModeEnabled && devDemoAccounts.length > 0 && (
            <>
              <div style={styles.divider} />
              <div style={styles.sectionTitleRow}>
                <span style={styles.sectionTitle}>Dev Account Switcher</span>
              </div>
              <div style={styles.accountList}>
                {devDemoAccounts.map((account) => {
                  const isSelected =
                    (account.username &&
                      account.username.toLowerCase() === currentUserId.toLowerCase()) ||
                    (account.role === 'owner' && !isDemoAccountUser(currentUser));
                  const AccIcon = account.icon;
                  return (
                    <button
                      key={account.key}
                      type="button"
                      onClick={() => handleSwitchAccount(account)}
                      disabled={switching}
                      style={{
                        ...styles.accountItem,
                        backgroundColor: isSelected ? 'var(--bg-hover)' : 'transparent',
                        cursor: switching ? 'wait' : 'pointer',
                      }}
                    >
                      <div
                        style={{
                          ...styles.accountIconBox,
                          backgroundColor: `${account.color}20`,
                          color: account.color,
                        }}
                      >
                        <AccIcon size={14} />
                      </div>
                      <div style={styles.accountTextCol}>
                        <span style={{ ...styles.accountName, fontWeight: isSelected ? '700' : '500' }}>
                          {account.label}
                        </span>
                        <span style={styles.accountSub}>{account.subLabel}</span>
                      </div>
                      {isSelected && (
                        <Check size={14} style={{ color: account.color, flexShrink: 0 }} />
                      )}
                    </button>
                  );
                })}
              </div>
            </>
          )}

          <div style={styles.divider} />

          {/* Logout Action */}
          <button type="button" onClick={handleUserLogout} style={styles.logoutBtn}>
            <LogOut size={14} style={{ color: 'var(--status-error, #ef4444)' }} />
            <span style={{ color: 'var(--status-error, #ef4444)', fontSize: '13px', fontWeight: '500' }}>
              Log Out
            </span>
          </button>
        </div>
      )}
    </div>
  );
}

const styles = {
  container: {
    position: 'relative',
    display: 'inline-flex',
    alignItems: 'center',
  },
  avatarBtn: {
    width: '34px',
    height: '34px',
    borderRadius: '50%',
    backgroundColor: 'var(--bg-hover)',
    border: '2px solid var(--border-medium)',
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',
    cursor: 'pointer',
    padding: 0,
    transition: 'all 0.15s ease',
    outline: 'none',
  },
  avatarText: {
    fontSize: '12px',
    fontWeight: '700',
    color: 'var(--text-primary)',
    letterSpacing: '0.5px',
  },
  dropdown: {
    position: 'absolute',
    top: 'calc(100% + 8px)',
    right: 0,
    width: '296px',
    backgroundColor: 'var(--bg-card)',
    border: '1px solid var(--border-medium)',
    borderRadius: 'var(--radius-lg, 12px)',
    boxShadow: '0 12px 32px rgba(0, 0, 0, 0.28)',
    padding: '8px',
    zIndex: 1000,
    animation: 'fadeIn 0.15s ease',
  },
  profileHeader: {
    display: 'flex',
    alignItems: 'center',
    gap: '10px',
    padding: '8px 8px 10px 8px',
  },
  headerAvatar: {
    width: '38px',
    height: '38px',
    borderRadius: '50%',
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',
    fontSize: '13px',
    fontWeight: '700',
    flexShrink: 0,
  },
  headerInfo: {
    display: 'flex',
    flexDirection: 'column',
    gap: '4px',
    overflow: 'hidden',
    flex: 1,
  },
  headerName: {
    fontSize: '14px',
    fontWeight: '700',
    color: 'var(--text-primary)',
    whiteSpace: 'nowrap',
    overflow: 'hidden',
    textOverflow: 'ellipsis',
  },
  headerSubtext: {
    fontSize: '11px',
    color: 'var(--text-muted)',
  },
  rolePillRow: {
    display: 'flex',
    alignItems: 'center',
    gap: '6px',
    overflow: 'hidden',
  },
  rolePill: {
    display: 'inline-flex',
    alignItems: 'center',
    gap: '4px',
    fontSize: '9.5px',
    fontWeight: '700',
    letterSpacing: '0.05em',
    padding: '2px 6px',
    borderRadius: '999px',
    border: '1px solid transparent',
    flexShrink: 0,
  },
  workspaceNameText: {
    fontSize: '11px',
    color: 'var(--text-muted)',
    whiteSpace: 'nowrap',
    overflow: 'hidden',
    textOverflow: 'ellipsis',
  },
  divider: {
    height: '1px',
    backgroundColor: 'var(--border-light)',
    margin: '6px 0',
  },
  surgeIdCard: {
    backgroundColor: 'var(--bg-secondary, var(--bg-hover))',
    border: '1px solid var(--border-light)',
    borderRadius: '8px',
    padding: '10px',
    margin: '4px 2px',
  },
  surgeIdHeader: {
    display: 'flex',
    alignItems: 'center',
    gap: '5px',
    marginBottom: '6px',
  },
  sectionTitleRow: {
    padding: '6px 8px 4px 8px',
  },
  sectionTitle: {
    fontSize: '10px',
    fontWeight: '700',
    color: 'var(--text-muted)',
    textTransform: 'uppercase',
    letterSpacing: '0.06em',
  },
  surgeIdRow: {
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: '8px',
  },
  surgeIdCode: {
    fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace',
    fontSize: '13.5px',
    fontWeight: '700',
    color: 'var(--text-primary)',
    letterSpacing: '0.03em',
    userSelect: 'all',
  },
  copyBtn: {
    display: 'inline-flex',
    alignItems: 'center',
    gap: '5px',
    padding: '4px 9px',
    borderRadius: '6px',
    border: '1px solid var(--border-medium)',
    backgroundColor: 'var(--bg-card)',
    fontSize: '11px',
    fontWeight: '600',
    cursor: 'pointer',
    transition: 'all 0.15s ease',
  },
  surgeIdHint: {
    fontSize: '10.5px',
    color: 'var(--text-muted)',
    margin: '6px 0 0 0',
    lineHeight: '1.35',
  },
  actionList: {
    display: 'flex',
    flexDirection: 'column',
    gap: '2px',
  },
  menuActionBtn: {
    display: 'flex',
    alignItems: 'center',
    gap: '8px',
    padding: '8px 10px',
    borderRadius: 'var(--radius-md, 8px)',
    border: 'none',
    backgroundColor: 'transparent',
    color: 'var(--text-primary)',
    fontSize: '13px',
    fontWeight: '500',
    width: '100%',
    textAlign: 'left',
    cursor: 'pointer',
    transition: 'background-color 0.12s ease',
  },
  accountList: {
    display: 'flex',
    flexDirection: 'column',
    gap: '2px',
  },
  accountItem: {
    display: 'flex',
    alignItems: 'center',
    gap: '10px',
    padding: '8px 10px',
    borderRadius: 'var(--radius-md, 8px)',
    border: 'none',
    width: '100%',
    textAlign: 'left',
    transition: 'background-color 0.12s ease',
  },
  accountIconBox: {
    width: '28px',
    height: '28px',
    borderRadius: '6px',
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',
    flexShrink: 0,
  },
  accountTextCol: {
    display: 'flex',
    flexDirection: 'column',
    flex: 1,
    overflow: 'hidden',
  },
  accountName: {
    fontSize: '13px',
    color: 'var(--text-primary)',
  },
  accountSub: {
    fontSize: '10.5px',
    color: 'var(--text-muted)',
    whiteSpace: 'nowrap',
    overflow: 'hidden',
    textOverflow: 'ellipsis',
  },
  logoutBtn: {
    display: 'flex',
    alignItems: 'center',
    gap: '8px',
    padding: '8px 10px',
    borderRadius: 'var(--radius-md, 8px)',
    border: 'none',
    backgroundColor: 'transparent',
    width: '100%',
    cursor: 'pointer',
    marginTop: '2px',
    transition: 'background-color 0.12s ease',
  },
};
