import { useState } from 'react';
import { X, ExternalLink, Mail, User, Briefcase, FlaskConical, Save, Camera } from 'lucide-react';
import { useUserStore, type UserSector } from '../../stores/UserStore';

const SECTORS: { value: UserSector; label: string; emoji: string }[] = [
  { value: 'general',       label: 'General Research',    emoji: '🔬' },
  { value: 'environmental', label: 'Environmental / EIA',  emoji: '🌿' },
  { value: 'medical',       label: 'Medical / Clinical',   emoji: '🏥' },
  { value: 'psychology',    label: 'Psychology',            emoji: '🧠' },
  { value: 'finance',       label: 'Finance / Economics',   emoji: '📈' },
  { value: 'social_science',label: 'Social Science',        emoji: '👥' },
  { value: 'data_science',  label: 'Data Science',          emoji: '📊' },
];

const field: React.CSSProperties = {
  padding: '8px 12px', borderRadius: 8, fontSize: 13,
  background: 'rgba(255,255,255,0.05)', border: '1px solid rgba(255,255,255,0.1)',
  color: '#f1f5f9', outline: 'none', width: '100%',
};

export function UserProfilePanel() {
  const {
    displayName, email, avatarUrl, githubUrl, role, sector, initials,
    isProfileOpen, closeProfile,
    setDisplayName, setEmail, setAvatarUrl, setGithubUrl, setRole, setSector,
  } = useUserStore();

  const [localName, setLocalName] = useState(displayName);
  const [localEmail, setLocalEmail] = useState(email);
  const [localAvatar, setLocalAvatar] = useState(avatarUrl);
  const [localGithub, setLocalGithub] = useState(githubUrl);
  const [localRole, setLocalRole] = useState(role);
  const [localSector, setLocalSector] = useState<UserSector>(sector);
  const [saved, setSaved] = useState(false);

  if (!isProfileOpen) return null;

  const handleSave = () => {
    setDisplayName(localName.trim() || 'Researcher');
    setEmail(localEmail.trim());
    setAvatarUrl(localAvatar.trim());
    setGithubUrl(localGithub.trim());
    setRole(localRole.trim());
    setSector(localSector);
    setSaved(true);
    setTimeout(() => { setSaved(false); closeProfile(); }, 800);
  };

  return (
    <>
      {/* Backdrop */}
      <div
        onClick={closeProfile}
        style={{ position: 'fixed', inset: 0, zIndex: 19999, background: 'rgba(0,0,0,0.5)', backdropFilter: 'blur(4px)' }}
      />

      {/* Panel */}
      <div style={{
        position: 'fixed', left: 56, top: 0, bottom: 0, width: 340, zIndex: 20000,
        background: '#0a0c12', borderRight: '1px solid rgba(255,255,255,0.1)',
        display: 'flex', flexDirection: 'column',
        animation: 'slideInLeft 180ms ease',
        boxShadow: '8px 0 40px rgba(0,0,0,0.6)',
      }}>
        {/* Header */}
        <div style={{ padding: '20px 20px 16px', borderBottom: '1px solid rgba(255,255,255,0.08)', display: 'flex', alignItems: 'center', gap: 12 }}>
          {/* Avatar */}
          <div style={{
            width: 52, height: 52, borderRadius: '50%', flexShrink: 0,
            background: localAvatar ? 'transparent' : 'linear-gradient(135deg,#6366f1,#8b5cf6)',
            display: 'flex', alignItems: 'center', justifyContent: 'center',
            fontSize: 18, fontWeight: 700, color: '#fff',
            overflow: 'hidden', border: '2px solid rgba(167,139,250,0.4)',
            position: 'relative', cursor: 'pointer',
          }}>
            {localAvatar
              ? <img src={localAvatar} alt="avatar" style={{ width: '100%', height: '100%', objectFit: 'cover' }} onError={() => setLocalAvatar('')} />
              : initials
            }
            <div style={{ position: 'absolute', inset: 0, background: 'rgba(0,0,0,0.4)', display: 'flex', alignItems: 'center', justifyContent: 'center', opacity: 0, transition: 'opacity 150ms' }}
              onMouseEnter={e => (e.currentTarget.style.opacity = '1')}
              onMouseLeave={e => (e.currentTarget.style.opacity = '0')}
            >
              <Camera size={14} color="#fff" />
            </div>
          </div>
          <div style={{ flex: 1, minWidth: 0 }}>
            <div style={{ fontSize: 15, fontWeight: 700, color: '#f1f5f9', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{localName || 'Researcher'}</div>
            <div style={{ fontSize: 11, color: 'rgba(255,255,255,0.4)', marginTop: 2 }}>{localRole || 'ARE Workspace'}</div>
          </div>
          <button onClick={closeProfile} style={{ background: 'none', border: 'none', color: 'rgba(255,255,255,0.4)', cursor: 'pointer', padding: 4 }}><X size={16} /></button>
        </div>

        {/* Form */}
        <div style={{ flex: 1, overflowY: 'auto', padding: '20px', display: 'flex', flexDirection: 'column', gap: 14 }}>
          <FormField icon={<User size={13} />} label="Display Name">
            <input style={field} value={localName} onChange={e => setLocalName(e.target.value)} placeholder="Your name" />
          </FormField>

          <FormField icon={<Mail size={13} />} label="Email">
            <input style={field} type="email" value={localEmail} onChange={e => setLocalEmail(e.target.value)} placeholder="you@institution.edu" />
          </FormField>

          <FormField icon={<ExternalLink size={13} />} label="GitHub Profile">
            <div style={{ display: 'flex', gap: 6 }}>
              <input style={{ ...field, flex: 1 }} value={localGithub} onChange={e => setLocalGithub(e.target.value)} placeholder="https://github.com/username" />
              {localGithub && (
                <a href={localGithub} target="_blank" rel="noreferrer" style={{ display: 'flex', alignItems: 'center', padding: '0 10px', background: 'rgba(255,255,255,0.05)', border: '1px solid rgba(255,255,255,0.1)', borderRadius: 8, color: 'rgba(255,255,255,0.5)', cursor: 'pointer' }}>
                  <ExternalLink size={12} />
                </a>
              )}
            </div>
          </FormField>

          <FormField icon={<Camera size={13} />} label="Avatar URL">
            <input style={field} value={localAvatar} onChange={e => setLocalAvatar(e.target.value)} placeholder="https://…/avatar.png" />
          </FormField>

          <FormField icon={<Briefcase size={13} />} label="Role / Title">
            <input style={field} value={localRole} onChange={e => setLocalRole(e.target.value)} placeholder="Research Scientist" />
          </FormField>

          <FormField icon={<FlaskConical size={13} />} label="Primary Sector">
            <select
              style={{ ...field, cursor: 'pointer' }}
              value={localSector}
              onChange={e => setLocalSector(e.target.value as UserSector)}
            >
              {SECTORS.map(s => (
                <option key={s.value} value={s.value} style={{ background: '#0a0c12' }}>
                  {s.emoji} {s.label}
                </option>
              ))}
            </select>
          </FormField>

          <div style={{ marginTop: 8, padding: '10px 12px', background: 'rgba(99,102,241,0.07)', border: '1px solid rgba(99,102,241,0.2)', borderRadius: 8, fontSize: 11, color: 'rgba(255,255,255,0.4)', lineHeight: 1.5 }}>
            🔒 Stored locally in your browser. Connect to Clerk or Supabase Auth to sync across devices.
          </div>
        </div>

        {/* Footer */}
        <div style={{ padding: '14px 20px', borderTop: '1px solid rgba(255,255,255,0.08)' }}>
          <button
            onClick={handleSave}
            style={{
              width: '100%', padding: '10px 0', borderRadius: 10, border: 'none',
              background: saved ? 'rgba(52,211,153,0.2)' : 'rgba(99,102,241,0.25)',
              color: saved ? '#34d399' : '#a78bfa', fontSize: 13, fontWeight: 700,
              cursor: 'pointer', display: 'flex', alignItems: 'center', justifyContent: 'center', gap: 6,
              transition: 'all 200ms',
            }}
          >
            <Save size={14} /> {saved ? 'Saved ✓' : 'Save Profile'}
          </button>
        </div>
      </div>
    </>
  );
}

function FormField({ icon, label, children }: { icon: React.ReactNode; label: string; children: React.ReactNode }) {
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 11, fontWeight: 600, color: 'rgba(255,255,255,0.45)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
        {icon} {label}
      </div>
      {children}
    </div>
  );
}
