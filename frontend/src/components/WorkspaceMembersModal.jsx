import React, { useState, useEffect, useMemo } from 'react';
import { workspaceServices } from '../services/workspaceServices';
import { hasWorkspacePermission } from '../utils/rbac';
import {
  X,
  Users,
  UserPlus,
  Crown,
  Trash2,
  Search,
  AlertCircle,
  CheckCircle2,
  Info,
  Loader2,
  KeyRound,
  ArrowRightLeft,
  History,
  Shield,
} from 'lucide-react';

export default function WorkspaceMembersModal({
  workspace,
  isOpen,
  onClose,
  onWorkspaceUpdated,
  inline = false,
}) {
  const [membersList, setMembersList] = useState([]);
  const [auditLogs, setAuditLogs] = useState([]);
  const [showAuditLogs, setShowAuditLogs] = useState(false);
  const [loading, setLoading] = useState(false);

  // UID lookup + Add member states
  const [uidInput, setUidInput] = useState('');
  const [resolvingUid, setResolvingUid] = useState(false);
  const [resolvedUser, setResolvedUser] = useState(null);
  const [uidLookupError, setUidLookupError] = useState(null);
  const [selectedRoleToAdd, setSelectedRoleToAdd] = useState('MEMBER');
  const [addingMember, setAddingMember] = useState(false);

  // Role update / remove / transfer states
  const [updatingUserId, setUpdatingUserId] = useState(null);
  const [removingUserId, setRemovingUserId] = useState(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState(null);
  const [transferTarget, setTransferTarget] = useState(null);
  const [transferring, setTransferring] = useState(false);
  const [togglingAdminPolicy, setTogglingAdminPolicy] = useState(false);

  const [searchQuery, setSearchQuery] = useState('');
  const [errorMsg, setErrorMsg] = useState(null);
  const [successMsg, setSuccessMsg] = useState(null);

  const role = (workspace?.role || '').toUpperCase();
  const isOwner = role === 'OWNER';
  const isAdmin = role === 'ADMIN';
  const canManageMembers = hasWorkspacePermission(workspace, 'workspace.members.manage');
  const canManageAdmins = hasWorkspacePermission(workspace, 'workspace.members.manage_admins');
  const canTransferOwnership = hasWorkspacePermission(workspace, 'workspace.transfer_ownership');
  const canViewAudit = hasWorkspacePermission(workspace, 'workspace.audit.view');
  const allowAdminMgmt = workspace?.allow_admin_member_management !== false;

  useEffect(() => {
    if ((inline || isOpen) && workspace?.id) {
      setErrorMsg(null);
      setSuccessMsg(null);
      setConfirmDeleteId(null);
      setTransferTarget(null);
      setUidInput('');
      setResolvedUser(null);
      setUidLookupError(null);
      setSelectedRoleToAdd('MEMBER');
      loadMembersData();
    }
  }, [inline, isOpen, workspace?.id]);

  const showNotification = (msg, isError = false) => {
    if (isError) {
      setErrorMsg(msg);
      setSuccessMsg(null);
    } else {
      setSuccessMsg(msg);
      setErrorMsg(null);
      setTimeout(() => setSuccessMsg(null), 4500);
    }
  };

  const loadMembersData = async () => {
    if (!workspace?.id) return;
    setLoading(true);
    try {
      const membersRes = await workspaceServices.listMembers(workspace.id);
      setMembersList(membersRes.data || []);
      if (canViewAudit) {
        try {
          const auditRes = await workspaceServices.listAuditLogs(workspace.id);
          setAuditLogs(auditRes.data || []);
        } catch {
          setAuditLogs([]);
        }
      }
    } catch (err) {
      console.error(err);
      showNotification(err.response?.data?.error || 'Failed to load workspace members.', true);
    } finally {
      setLoading(false);
    }
  };

  const handleLookupUid = async (e) => {
    if (e) e.preventDefault();
    const cleaned = uidInput.trim().toLowerCase();
    if (!cleaned) {
      setUidLookupError('Please enter a Surge UID (e.g., usr_a7k9m2).');
      setResolvedUser(null);
      return;
    }

    setResolvingUid(true);
    setUidLookupError(null);
    setResolvedUser(null);
    try {
      const res = await workspaceServices.resolveUid(cleaned);
      setResolvedUser(res.data);
    } catch (err) {
      setUidLookupError(err.response?.data?.error || 'Could not resolve Surge UID.');
    } finally {
      setResolvingUid(false);
    }
  };

  const handleAddMember = async (e) => {
    e.preventDefault();
    if (!resolvedUser?.surge_uid) {
      showNotification('Please look up and verify a valid Surge UID first.', true);
      return;
    }

    setAddingMember(true);
    setErrorMsg(null);
    try {
      await workspaceServices.addMember(workspace.id, {
        surge_uid: resolvedUser.surge_uid,
        role: selectedRoleToAdd,
      });
      showNotification(`Added ${resolvedUser.name} (${resolvedUser.surge_uid}) as ${selectedRoleToAdd}.`);
      setUidInput('');
      setResolvedUser(null);
      setUidLookupError(null);
      setSelectedRoleToAdd('MEMBER');
      await loadMembersData();
      if (onWorkspaceUpdated) onWorkspaceUpdated();
    } catch (err) {
      console.error(err);
      showNotification(err.response?.data?.error || 'Failed to add member.', true);
    } finally {
      setAddingMember(false);
    }
  };

  const handleUpdateRole = async (memberUser, newRole) => {
    const identifier = memberUser.surge_uid || memberUser.id;
    setUpdatingUserId(memberUser.id);
    setErrorMsg(null);
    try {
      await workspaceServices.updateMemberRole(workspace.id, identifier, { role: newRole });
      setMembersList((prev) =>
        prev.map((m) => (m.user.id === memberUser.id ? { ...m, role: newRole } : m))
      );
      showNotification(`Updated ${memberUser.name || memberUser.first_name}'s role to ${newRole}.`);
      await loadMembersData();
      if (onWorkspaceUpdated) onWorkspaceUpdated();
    } catch (err) {
      console.error(err);
      showNotification(err.response?.data?.error || 'Failed to update member role.', true);
      await loadMembersData();
    } finally {
      setUpdatingUserId(null);
    }
  };

  const handleRemoveMember = async (memberUser) => {
    const identifier = memberUser.surge_uid || memberUser.id;
    setRemovingUserId(memberUser.id);
    setErrorMsg(null);
    try {
      await workspaceServices.removeMember(workspace.id, identifier);
      setMembersList((prev) => prev.filter((m) => m.user.id !== memberUser.id));
      setConfirmDeleteId(null);
      showNotification(`Removed ${memberUser.name || memberUser.first_name} from workspace.`);
      await loadMembersData();
      if (onWorkspaceUpdated) onWorkspaceUpdated();
    } catch (err) {
      console.error(err);
      showNotification(err.response?.data?.error || 'Failed to remove member.', true);
    } finally {
      setRemovingUserId(null);
    }
  };

  const handleTransferOwnership = async () => {
    if (!transferTarget?.surge_uid) return;
    setTransferring(true);
    setErrorMsg(null);
    try {
      await workspaceServices.transferOwnership(workspace.id, {
        target_surge_uid: transferTarget.surge_uid,
      });
      showNotification(
        `Transferred workspace ownership to ${transferTarget.name || transferTarget.first_name} (${transferTarget.surge_uid}).`
      );
      setTransferTarget(null);
      await loadMembersData();
      if (onWorkspaceUpdated) await onWorkspaceUpdated();
    } catch (err) {
      console.error(err);
      showNotification(err.response?.data?.error || 'Ownership transfer failed.', true);
    } finally {
      setTransferring(false);
    }
  };

  const handleToggleAdminManagement = async () => {
    if (!isOwner || togglingAdminPolicy) return;
    setTogglingAdminPolicy(true);
    setErrorMsg(null);
    try {
      await workspaceServices.updateSettings(workspace.id, {
        allow_admin_member_management: !allowAdminMgmt,
      });
      showNotification(
        !allowAdminMgmt
          ? 'Admins can now add and manage Member/Viewer roles.'
          : 'Admin member management has been restricted to Owner only.'
      );
      if (onWorkspaceUpdated) await onWorkspaceUpdated();
    } catch (err) {
      showNotification(err.response?.data?.error || 'Failed to update admin policy.', true);
    } finally {
      setTogglingAdminPolicy(false);
    }
  };

  const filteredMembers = useMemo(() => {
    if (!searchQuery.trim()) return membersList;
    const q = searchQuery.toLowerCase();
    return membersList.filter((m) => {
      const name = (m.user?.name || m.user?.first_name || '').toLowerCase();
      const uid = (m.user?.surge_uid || '').toLowerCase();
      const mRole = (m.role || '').toLowerCase();
      return name.includes(q) || uid.includes(q) || mRole.includes(q);
    });
  }, [membersList, searchQuery]);

  const getInitials = (name, uid) => {
    const trimmed = (name || '').trim();
    if (trimmed) {
      const parts = trimmed.split(/\s+/).filter(Boolean);
      if (parts.length >= 2) return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
      return trimmed.substring(0, 2).toUpperCase();
    }
    return (uid || 'U').substring(0, 2).toUpperCase();
  };

  const getRoleBadgeStyle = (r) => {
    switch (r) {
      case 'OWNER':
        return {
          background: 'rgba(139, 92, 246, 0.15)',
          color: '#8b5cf6',
          border: '1px solid rgba(139, 92, 246, 0.35)',
        };
      case 'ADMIN':
        return {
          background: 'rgba(59, 130, 246, 0.15)',
          color: '#3b82f6',
          border: '1px solid rgba(59, 130, 246, 0.3)',
        };
      case 'VIEWER':
        return {
          background: 'rgba(107, 114, 128, 0.15)',
          color: 'var(--text-secondary)',
          border: '1px solid rgba(107, 114, 128, 0.3)',
        };
      case 'MEMBER':
      default:
        return {
          background: 'rgba(16, 185, 129, 0.12)',
          color: '#10b981',
          border: '1px solid rgba(16, 185, 129, 0.25)',
        };
    }
  };

  const canModifyMemberRow = (member) => {
    if (!canManageMembers) return false;
    if (isOwner) return true;
    if (isAdmin) {
      return member.role !== 'ADMIN' && member.role !== 'OWNER';
    }
    return false;
  };

  if ((!inline && !isOpen) || !workspace) return null;

  const ownerName = workspace.owner?.name || workspace.owner?.first_name || workspace.owner?.username || 'Workspace Owner';
  const ownerUid = workspace.owner?.surge_uid || '';

  const content = (
    <div style={inline ? styles.inlineCard : styles.modalCard} onClick={(e) => e.stopPropagation()}>
      {/* Header */}
      <div style={styles.header}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
          <div style={styles.headerIconBox}>
            <Users size={18} style={{ color: 'var(--text-primary)' }} />
          </div>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
              <h3 style={styles.headerTitle}>Workspace Members & Roles</h3>
              <span style={styles.workspaceBadge}>{workspace.name}</span>
              <span style={{ ...styles.roleBadge, ...getRoleBadgeStyle(role) }}>
                Your Role: {role}
              </span>
            </div>
            <p style={styles.headerSubtitle}>
              Invite registered Surge Suite users by Surge UID and enforce workspace-scoped RBAC.
            </p>
          </div>
        </div>
        {!inline && onClose && (
          <button onClick={onClose} style={styles.closeBtn} title="Close dialog">
            <X size={18} />
          </button>
        )}
      </div>

      {/* Notifications */}
      {errorMsg && (
        <div style={styles.alertError}>
          <AlertCircle size={15} style={{ marginRight: '8px', flexShrink: 0 }} />
          <span>{errorMsg}</span>
        </div>
      )}
      {successMsg && (
        <div style={styles.alertSuccess}>
          <CheckCircle2 size={15} style={{ marginRight: '8px', flexShrink: 0 }} />
          <span>{successMsg}</span>
        </div>
      )}

      <div style={styles.body}>
        {/* Non-Manager Info Banner */}
        {!canManageMembers && (
          <div style={styles.infoBanner}>
            <Info size={16} style={{ color: 'var(--text-secondary)', flexShrink: 0 }} />
            <span>
              You are viewing this workspace as a <strong>{role}</strong>.{' '}
              {isAdmin && !allowAdminMgmt
                ? 'Admin member management is currently disabled by the workspace owner.'
                : 'Member management and role adjustments are restricted to the workspace owner and authorized admins.'}
            </span>
          </div>
        )}

        {/* Owner Policy Toggle for Admin Member Management */}
        {isOwner && (
          <div style={styles.policyRow}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
              <Shield size={14} style={{ color: 'var(--text-secondary)' }} />
              <div>
                <div style={{ fontSize: '12.5px', fontWeight: '600', color: 'var(--text-primary)' }}>
                  Allow Admins to manage Member &amp; Viewer roles
                </div>
                <div style={{ fontSize: '11px', color: 'var(--text-muted)' }}>
                  Admins can never add Admins, modify other Admins, or transfer/remove the Owner.
                </div>
              </div>
            </div>
            <button
              type="button"
              onClick={handleToggleAdminManagement}
              disabled={togglingAdminPolicy}
              style={{
                ...styles.toggleBtn,
                backgroundColor: allowAdminMgmt ? 'rgba(16, 185, 129, 0.16)' : 'var(--bg-hover)',
                color: allowAdminMgmt ? '#10b981' : 'var(--text-muted)',
                borderColor: allowAdminMgmt ? 'rgba(16, 185, 129, 0.35)' : 'var(--border-medium)',
              }}
            >
              {allowAdminMgmt ? 'Enabled' : 'Owner Only'}
            </button>
          </div>
        )}

        {/* Add Member by Surge UID */}
        {canManageMembers && (
          <div style={styles.addMemberSection}>
            <div style={styles.sectionHeader}>
              <UserPlus size={14} style={{ color: 'var(--text-muted)', marginRight: '6px' }} />
              <h4 style={styles.sectionTitle}>Add Member by Surge UID</h4>
            </div>

            <form onSubmit={handleLookupUid} style={styles.lookupRow}>
              <div style={{ flex: 1 }}>
                <label style={styles.inputLabel}>Surge UID</label>
                <div style={{ display: 'flex', gap: '8px' }}>
                  <div style={styles.uidInputWrap}>
                    <KeyRound size={13} style={{ color: 'var(--text-muted)', flexShrink: 0 }} />
                    <input
                      type="text"
                      value={uidInput}
                      maxLength={10}
                      onChange={(e) => {
                        setUidInput(e.target.value);
                        setResolvedUser(null);
                        setUidLookupError(null);
                      }}
                      placeholder="usr_a7k9m2"
                      style={styles.uidInput}
                      disabled={resolvingUid || addingMember}
                    />
                  </div>
                  <button
                    type="submit"
                    style={styles.btnLookup}
                    disabled={resolvingUid || !uidInput.trim()}
                  >
                    {resolvingUid ? (
                      <Loader2 size={13} className="animate-spin" />
                    ) : (
                      'Look Up'
                    )}
                  </button>
                </div>
              </div>
            </form>

            {uidLookupError && (
              <div style={styles.lookupError}>
                <AlertCircle size={13} style={{ flexShrink: 0 }} />
                <span>{uidLookupError}</span>
              </div>
            )}

            {/* User Identity Preview + Role Assignment */}
            {resolvedUser && (
              <form onSubmit={handleAddMember} style={styles.previewCard}>
                <div style={styles.previewIdentity}>
                  <div style={styles.avatarCircle}>
                    {getInitials(resolvedUser.name, resolvedUser.surge_uid)}
                  </div>
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
                      <span style={styles.memberName}>{resolvedUser.name}</span>
                      <code style={styles.uidPill}>{resolvedUser.surge_uid}</code>
                    </div>
                    <span style={styles.memberMeta}>
                      Verified Surge Suite user
                      {resolvedUser.joined_at
                        ? ` • Joined ${new Date(resolvedUser.joined_at).toLocaleDateString()}`
                        : ''}
                    </span>
                  </div>
                </div>

                <div style={styles.previewActions}>
                  <div style={{ width: '140px' }}>
                    <label style={styles.inputLabel}>Assign Role</label>
                    <select
                      value={selectedRoleToAdd}
                      onChange={(e) => setSelectedRoleToAdd(e.target.value)}
                      style={styles.selectInput}
                      disabled={addingMember}
                    >
                      {canManageAdmins && <option value="ADMIN">Admin</option>}
                      <option value="MEMBER">Member</option>
                      <option value="VIEWER">Viewer</option>
                    </select>
                  </div>
                  <button
                    type="submit"
                    style={styles.btnAdd}
                    disabled={addingMember}
                  >
                    {addingMember ? (
                      <>
                        <Loader2 size={13} className="animate-spin" style={{ marginRight: '6px' }} />
                        Adding...
                      </>
                    ) : (
                      <>
                        <UserPlus size={13} style={{ marginRight: '6px' }} />
                        Add Member
                      </>
                    )}
                  </button>
                </div>
              </form>
            )}
          </div>
        )}

        {/* Transfer Ownership Confirmation Banner (Owner Only) */}
        {isOwner && transferTarget && (
          <div style={styles.transferConfirmCard}>
            <div style={{ display: 'flex', alignItems: 'flex-start', gap: '10px' }}>
              <ArrowRightLeft size={16} style={{ color: '#eab308', flexShrink: 0, marginTop: '2px' }} />
              <div style={{ flex: 1 }}>
                <div style={{ fontSize: '13px', fontWeight: '700', color: 'var(--text-primary)' }}>
                  Confirm Workspace Ownership Transfer
                </div>
                <p style={{ fontSize: '12px', color: 'var(--text-secondary)', margin: '4px 0 10px 0' }}>
                  Transferring ownership of <strong>{workspace.name}</strong> to{' '}
                  <strong>{transferTarget.name || transferTarget.first_name}</strong> ({transferTarget.surge_uid}) will make them the new OWNER and change your role to ADMIN.
                </p>
                <div style={{ display: 'flex', gap: '8px' }}>
                  <button
                    type="button"
                    onClick={handleTransferOwnership}
                    disabled={transferring}
                    style={styles.btnTransferConfirm}
                  >
                    {transferring ? 'Transferring...' : 'Confirm Transfer'}
                  </button>
                  <button
                    type="button"
                    onClick={() => setTransferTarget(null)}
                    disabled={transferring}
                    style={styles.btnCancelSmall}
                  >
                    Cancel
                  </button>
                </div>
              </div>
            </div>
          </div>
        )}

        {/* Search & Count */}
        <div style={styles.listControls}>
          <div style={styles.searchWrap}>
            <Search size={14} style={{ color: 'var(--text-muted)', marginRight: '8px' }} />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search members by name, Surge UID, or role..."
              style={styles.searchInput}
            />
          </div>
          <span style={styles.countBadge}>
            {membersList.length + 1} {membersList.length + 1 === 1 ? 'Member' : 'Members'}
          </span>
        </div>

        {/* Members List */}
        {loading ? (
          <div style={styles.loadingState}>
            <Loader2 size={20} className="animate-spin" style={{ color: 'var(--text-muted)' }} />
            <span>Loading workspace members...</span>
          </div>
        ) : (
          <div style={styles.memberList}>
            {/* Owner Row (Always Protected) */}
            <div style={styles.memberRow}>
              <div style={styles.memberLeft}>
                <div style={{ ...styles.avatarCircle, background: 'rgba(139, 92, 246, 0.16)', color: '#8b5cf6' }}>
                  {getInitials(ownerName, ownerUid)}
                </div>
                <div style={{ minWidth: 0 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap' }}>
                    <span style={styles.memberName}>{ownerName}</span>
                    <Crown size={13} style={{ color: '#eab308' }} />
                    {ownerUid && <code style={styles.uidPill}>{ownerUid}</code>}
                  </div>
                  <span style={styles.memberMeta}>Primary Workspace Owner • Active</span>
                </div>
              </div>
              <span style={{ ...styles.roleBadge, ...getRoleBadgeStyle('OWNER') }}>OWNER</span>
            </div>

            {/* Member Rows */}
            {filteredMembers.length === 0 ? (
              <div style={styles.emptyState}>
                {membersList.length === 0
                  ? 'No additional members yet. Enter a user’s Surge UID above to invite them.'
                  : 'No members match your search.'}
              </div>
            ) : (
              filteredMembers.map((member) => {
                const mUser = member.user;
                const mName = mUser?.name || mUser?.first_name || mUser?.username || 'User';
                const mUid = mUser?.surge_uid || '';
                const rowEditable = canModifyMemberRow(member);
                const isUpdating = updatingUserId === mUser.id;
                const isRemoving = removingUserId === mUser.id;
                const isConfirming = confirmDeleteId === mUser.id;

                return (
                  <div key={member.id} style={styles.memberRow}>
                    <div style={styles.memberLeft}>
                      <div style={styles.avatarCircle}>
                        {getInitials(mName, mUid)}
                      </div>
                      <div style={{ minWidth: 0 }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap' }}>
                          <span style={styles.memberName}>{mName}</span>
                          {mUid && <code style={styles.uidPill}>{mUid}</code>}
                          <span style={styles.statusPill}>{member.status || 'ACTIVE'}</span>
                        </div>
                        <span style={styles.memberMeta}>
                          Joined {new Date(member.joined_at || member.created_at).toLocaleDateString()}
                        </span>
                      </div>
                    </div>

                    <div style={styles.memberRight}>
                      {rowEditable ? (
                        <select
                          value={member.role}
                          onChange={(e) => handleUpdateRole(mUser, e.target.value)}
                          disabled={isUpdating || isRemoving}
                          style={styles.roleSelectInline}
                          aria-label={`Role for ${mName}`}
                        >
                          {canManageAdmins && <option value="ADMIN">ADMIN</option>}
                          <option value="MEMBER">MEMBER</option>
                          <option value="VIEWER">VIEWER</option>
                        </select>
                      ) : (
                        <span style={{ ...styles.roleBadge, ...getRoleBadgeStyle(member.role) }}>
                          {member.role}
                        </span>
                      )}

                      {canTransferOwnership && mUid && (
                        <button
                          type="button"
                          onClick={() => setTransferTarget(mUser)}
                          style={styles.iconActionBtn}
                          title={`Transfer workspace ownership to ${mName}`}
                        >
                          <ArrowRightLeft size={13} />
                        </button>
                      )}

                      {rowEditable && (
                        isConfirming ? (
                          <div style={{ display: 'flex', gap: '4px' }}>
                            <button
                              type="button"
                              onClick={() => handleRemoveMember(mUser)}
                              disabled={isRemoving}
                              style={styles.btnDangerSmall}
                            >
                              {isRemoving ? '...' : 'Confirm'}
                            </button>
                            <button
                              type="button"
                              onClick={() => setConfirmDeleteId(null)}
                              style={styles.btnCancelSmall}
                            >
                              Cancel
                            </button>
                          </div>
                        ) : (
                          <button
                            type="button"
                            onClick={() => setConfirmDeleteId(mUser.id)}
                            style={styles.btnTrash}
                            title={`Remove ${mName}`}
                          >
                            <Trash2 size={14} />
                          </button>
                        )
                      )}
                    </div>
                  </div>
                );
              })
            )}
          </div>
        )}

        {/* Governance Audit Log Section (Owner & Admin) */}
        {canViewAudit && (
          <div style={styles.auditSection}>
            <button
              type="button"
              onClick={() => setShowAuditLogs(!showAuditLogs)}
              style={styles.auditToggleBtn}
            >
              <History size={14} />
              <span>Membership &amp; Role Audit Log ({auditLogs.length})</span>
            </button>
            {showAuditLogs && (
              <div style={styles.auditList}>
                {auditLogs.length === 0 ? (
                  <div style={styles.emptyState}>No membership changes recorded yet.</div>
                ) : (
                  auditLogs.slice(0, 20).map((log) => (
                    <div key={log.id} style={styles.auditItem}>
                      <span style={styles.auditAction}>{log.action.replace(/_/g, ' ')}</span>
                      <span style={styles.auditDesc}>
                        {log.actor?.name || 'System'} → {log.target_user?.name || log.details?.target_surge_uid || 'Workspace'}
                        {log.details?.new_role ? ` (${log.details.previous_role} → ${log.details.new_role})` : ''}
                        {log.details?.role ? ` (${log.details.role})` : ''}
                      </span>
                      <span style={styles.auditTime}>
                        {new Date(log.created_at).toLocaleString()}
                      </span>
                    </div>
                  ))
                )}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );

  if (inline) {
    return content;
  }

  return (
    <div style={styles.overlay} onClick={onClose}>
      {content}
    </div>
  );
}

const styles = {
  overlay: {
    position: 'fixed',
    inset: 0,
    backgroundColor: 'rgba(0, 0, 0, 0.55)',
    backdropFilter: 'blur(4px)',
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',
    zIndex: 1200,
    padding: '20px',
  },
  modalCard: {
    width: '100%',
    maxWidth: '720px',
    maxHeight: '88vh',
    display: 'flex',
    flexDirection: 'column',
    backgroundColor: 'var(--bg-card)',
    border: '1px solid var(--border-medium)',
    borderRadius: '14px',
    boxShadow: '0 24px 48px rgba(0, 0, 0, 0.35)',
    overflow: 'hidden',
  },
  inlineCard: {
    width: '100%',
    maxWidth: '920px',
    margin: '0 auto',
    display: 'flex',
    flexDirection: 'column',
    backgroundColor: 'var(--bg-card)',
    border: '1px solid var(--border-medium)',
    borderRadius: '14px',
    overflow: 'hidden',
  },
  header: {
    display: 'flex',
    alignItems: 'flex-start',
    justifyContent: 'space-between',
    padding: '18px 20px',
    borderBottom: '1px solid var(--border-light)',
  },
  headerIconBox: {
    width: '36px',
    height: '36px',
    borderRadius: '10px',
    backgroundColor: 'var(--bg-hover)',
    border: '1px solid var(--border-light)',
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',
    flexShrink: 0,
  },
  headerTitle: {
    margin: 0,
    fontSize: '16px',
    fontWeight: '700',
    color: 'var(--text-primary)',
  },
  headerSubtitle: {
    margin: '4px 0 0 0',
    fontSize: '12px',
    color: 'var(--text-muted)',
  },
  workspaceBadge: {
    fontSize: '11px',
    fontWeight: '600',
    padding: '2px 8px',
    borderRadius: '999px',
    backgroundColor: 'var(--bg-hover)',
    color: 'var(--text-secondary)',
    border: '1px solid var(--border-light)',
  },
  roleBadge: {
    fontSize: '10px',
    fontWeight: '700',
    padding: '2px 8px',
    borderRadius: '999px',
    letterSpacing: '0.04em',
    textTransform: 'uppercase',
  },
  closeBtn: {
    background: 'transparent',
    border: 'none',
    color: 'var(--text-muted)',
    cursor: 'pointer',
    padding: '4px',
    borderRadius: '6px',
  },
  alertError: {
    display: 'flex',
    alignItems: 'center',
    margin: '12px 20px 0 20px',
    padding: '10px 12px',
    borderRadius: '8px',
    backgroundColor: 'rgba(239, 68, 68, 0.1)',
    border: '1px solid rgba(239, 68, 68, 0.25)',
    color: 'var(--status-error, #ef4444)',
    fontSize: '12.5px',
  },
  alertSuccess: {
    display: 'flex',
    alignItems: 'center',
    margin: '12px 20px 0 20px',
    padding: '10px 12px',
    borderRadius: '8px',
    backgroundColor: 'rgba(16, 185, 129, 0.1)',
    border: '1px solid rgba(16, 185, 129, 0.25)',
    color: '#10b981',
    fontSize: '12.5px',
  },
  body: {
    padding: '18px 20px',
    overflowY: 'auto',
    display: 'flex',
    flexDirection: 'column',
    gap: '16px',
  },
  infoBanner: {
    display: 'flex',
    alignItems: 'center',
    gap: '10px',
    padding: '10px 12px',
    borderRadius: '8px',
    backgroundColor: 'var(--bg-hover)',
    border: '1px solid var(--border-light)',
    fontSize: '12px',
    color: 'var(--text-secondary)',
  },
  policyRow: {
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: '12px',
    padding: '10px 12px',
    borderRadius: '10px',
    backgroundColor: 'var(--bg-secondary, var(--bg-hover))',
    border: '1px solid var(--border-light)',
  },
  toggleBtn: {
    padding: '5px 12px',
    borderRadius: '999px',
    border: '1px solid var(--border-medium)',
    fontSize: '11.5px',
    fontWeight: '600',
    cursor: 'pointer',
    flexShrink: 0,
  },
  addMemberSection: {
    padding: '14px',
    borderRadius: '10px',
    backgroundColor: 'var(--bg-secondary, var(--bg-hover))',
    border: '1px solid var(--border-light)',
    display: 'flex',
    flexDirection: 'column',
    gap: '10px',
  },
  sectionHeader: {
    display: 'flex',
    alignItems: 'center',
  },
  sectionTitle: {
    margin: 0,
    fontSize: '12.5px',
    fontWeight: '700',
    color: 'var(--text-primary)',
    textTransform: 'uppercase',
    letterSpacing: '0.04em',
  },
  lookupRow: {
    display: 'flex',
    gap: '10px',
    alignItems: 'flex-end',
  },
  inputLabel: {
    display: 'block',
    fontSize: '11px',
    fontWeight: '600',
    color: 'var(--text-muted)',
    marginBottom: '4px',
  },
  uidInputWrap: {
    flex: 1,
    display: 'flex',
    alignItems: 'center',
    gap: '8px',
    padding: '8px 10px',
    borderRadius: '8px',
    backgroundColor: 'var(--bg-input, var(--bg-card))',
    border: '1px solid var(--border-medium)',
  },
  uidInput: {
    flex: 1,
    border: 'none',
    outline: 'none',
    background: 'transparent',
    color: 'var(--text-primary)',
    fontSize: '13px',
    fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace',
  },
  btnLookup: {
    padding: '8px 14px',
    borderRadius: '8px',
    border: '1px solid var(--border-medium)',
    backgroundColor: 'var(--bg-card)',
    color: 'var(--text-primary)',
    fontSize: '12.5px',
    fontWeight: '600',
    cursor: 'pointer',
    minWidth: '84px',
    display: 'inline-flex',
    alignItems: 'center',
    justifyContent: 'center',
  },
  lookupError: {
    display: 'flex',
    alignItems: 'center',
    gap: '6px',
    fontSize: '12px',
    color: 'var(--status-error, #ef4444)',
  },
  previewCard: {
    padding: '12px',
    borderRadius: '8px',
    backgroundColor: 'var(--bg-card)',
    border: '1px solid var(--border-medium)',
    display: 'flex',
    flexDirection: 'column',
    gap: '12px',
  },
  previewIdentity: {
    display: 'flex',
    alignItems: 'center',
    gap: '10px',
  },
  previewActions: {
    display: 'flex',
    alignItems: 'flex-end',
    justifyContent: 'space-between',
    gap: '10px',
    flexWrap: 'wrap',
  },
  selectInput: {
    width: '100%',
    padding: '8px 10px',
    borderRadius: '8px',
    border: '1px solid var(--border-medium)',
    backgroundColor: 'var(--bg-input, var(--bg-card))',
    color: 'var(--text-primary)',
    fontSize: '12.5px',
    outline: 'none',
  },
  btnAdd: {
    display: 'inline-flex',
    alignItems: 'center',
    padding: '8px 16px',
    borderRadius: '8px',
    border: 'none',
    backgroundColor: 'var(--btn-primary-bg, var(--text-primary))',
    color: 'var(--btn-primary-text, var(--bg-card))',
    fontSize: '12.5px',
    fontWeight: '600',
    cursor: 'pointer',
  },
  transferConfirmCard: {
    padding: '12px 14px',
    borderRadius: '10px',
    backgroundColor: 'rgba(234, 179, 8, 0.08)',
    border: '1px solid rgba(234, 179, 8, 0.35)',
  },
  btnTransferConfirm: {
    padding: '6px 12px',
    borderRadius: '6px',
    border: 'none',
    backgroundColor: '#eab308',
    color: '#111827',
    fontSize: '12px',
    fontWeight: '700',
    cursor: 'pointer',
  },
  listControls: {
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: '10px',
  },
  searchWrap: {
    flex: 1,
    display: 'flex',
    alignItems: 'center',
    padding: '7px 10px',
    borderRadius: '8px',
    border: '1px solid var(--border-light)',
    backgroundColor: 'var(--bg-input, var(--bg-secondary))',
  },
  searchInput: {
    flex: 1,
    border: 'none',
    outline: 'none',
    background: 'transparent',
    color: 'var(--text-primary)',
    fontSize: '12.5px',
  },
  countBadge: {
    fontSize: '11.5px',
    fontWeight: '600',
    color: 'var(--text-muted)',
    flexShrink: 0,
  },
  loadingState: {
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',
    gap: '8px',
    padding: '28px',
    color: 'var(--text-muted)',
    fontSize: '13px',
  },
  memberList: {
    display: 'flex',
    flexDirection: 'column',
    gap: '8px',
  },
  memberRow: {
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: '12px',
    padding: '10px 12px',
    borderRadius: '10px',
    border: '1px solid var(--border-light)',
    backgroundColor: 'var(--bg-card)',
  },
  memberLeft: {
    display: 'flex',
    alignItems: 'center',
    gap: '10px',
    minWidth: 0,
    flex: 1,
  },
  memberRight: {
    display: 'flex',
    alignItems: 'center',
    gap: '8px',
    flexShrink: 0,
  },
  avatarCircle: {
    width: '34px',
    height: '34px',
    borderRadius: '50%',
    backgroundColor: 'var(--bg-hover)',
    color: 'var(--text-primary)',
    fontSize: '12px',
    fontWeight: '700',
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',
    flexShrink: 0,
  },
  memberName: {
    fontSize: '13px',
    fontWeight: '600',
    color: 'var(--text-primary)',
  },
  uidPill: {
    fontSize: '11px',
    fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace',
    padding: '1px 6px',
    borderRadius: '5px',
    backgroundColor: 'var(--bg-hover)',
    color: 'var(--text-secondary)',
    border: '1px solid var(--border-light)',
  },
  statusPill: {
    fontSize: '9.5px',
    fontWeight: '700',
    padding: '1px 6px',
    borderRadius: '999px',
    backgroundColor: 'rgba(16, 185, 129, 0.12)',
    color: '#10b981',
  },
  memberMeta: {
    display: 'block',
    fontSize: '11px',
    color: 'var(--text-muted)',
    marginTop: '2px',
  },
  roleSelectInline: {
    padding: '5px 8px',
    borderRadius: '6px',
    border: '1px solid var(--border-medium)',
    backgroundColor: 'var(--bg-input, var(--bg-card))',
    color: 'var(--text-primary)',
    fontSize: '11.5px',
    fontWeight: '600',
    cursor: 'pointer',
  },
  iconActionBtn: {
    padding: '6px',
    borderRadius: '6px',
    border: '1px solid var(--border-light)',
    backgroundColor: 'transparent',
    color: 'var(--text-secondary)',
    cursor: 'pointer',
    display: 'inline-flex',
    alignItems: 'center',
  },
  btnTrash: {
    padding: '6px',
    borderRadius: '6px',
    border: '1px solid transparent',
    backgroundColor: 'transparent',
    color: 'var(--status-error, #ef4444)',
    cursor: 'pointer',
    display: 'inline-flex',
    alignItems: 'center',
  },
  btnDangerSmall: {
    padding: '4px 8px',
    borderRadius: '6px',
    border: 'none',
    backgroundColor: 'var(--status-error, #ef4444)',
    color: '#fff',
    fontSize: '11px',
    fontWeight: '600',
    cursor: 'pointer',
  },
  btnCancelSmall: {
    padding: '4px 8px',
    borderRadius: '6px',
    border: '1px solid var(--border-medium)',
    backgroundColor: 'transparent',
    color: 'var(--text-secondary)',
    fontSize: '11px',
    fontWeight: '600',
    cursor: 'pointer',
  },
  emptyState: {
    padding: '20px',
    textAlign: 'center',
    fontSize: '12.5px',
    color: 'var(--text-muted)',
  },
  auditSection: {
    borderTop: '1px solid var(--border-light)',
    paddingTop: '12px',
  },
  auditToggleBtn: {
    display: 'inline-flex',
    alignItems: 'center',
    gap: '6px',
    background: 'transparent',
    border: 'none',
    color: 'var(--text-secondary)',
    fontSize: '12px',
    fontWeight: '600',
    cursor: 'pointer',
    padding: 0,
  },
  auditList: {
    marginTop: '10px',
    display: 'flex',
    flexDirection: 'column',
    gap: '6px',
    maxHeight: '180px',
    overflowY: 'auto',
  },
  auditItem: {
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: '8px',
    padding: '6px 10px',
    borderRadius: '6px',
    backgroundColor: 'var(--bg-hover)',
    fontSize: '11.5px',
    flexWrap: 'wrap',
  },
  auditAction: {
    fontWeight: '700',
    fontSize: '10px',
    letterSpacing: '0.04em',
    color: 'var(--text-primary)',
  },
  auditDesc: {
    flex: 1,
    color: 'var(--text-secondary)',
  },
  auditTime: {
    fontSize: '10.5px',
    color: 'var(--text-muted)',
  },
};
