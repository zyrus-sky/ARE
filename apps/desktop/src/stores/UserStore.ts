/**
 * UserStore — local user profile with localStorage persistence.
 * Shaped to match Clerk/Supabase user objects for drop-in auth migration later.
 */
import { create } from 'zustand';
import { persist } from 'zustand/middleware';

export type UserSector =
  | 'general' | 'environmental' | 'medical'
  | 'psychology' | 'finance' | 'social_science' | 'data_science';

export interface UserProfile {
  displayName: string;
  email: string;
  avatarUrl: string;
  githubUrl: string;
  role: string;
  sector: UserSector;
  initials: string;
}

interface UserStoreState extends UserProfile {
  isProfileOpen: boolean;
  setDisplayName: (name: string) => void;
  setEmail: (email: string) => void;
  setAvatarUrl: (url: string) => void;
  setGithubUrl: (url: string) => void;
  setRole: (role: string) => void;
  setSector: (sector: UserSector) => void;
  openProfile: () => void;
  closeProfile: () => void;
}

function getInitials(name: string): string {
  return name.split(' ').filter(Boolean).slice(0, 2)
    .map((w) => w[0].toUpperCase()).join('');
}

export const useUserStore = create<UserStoreState>()(
  persist(
    (set) => ({
      displayName: 'Researcher',
      email: '',
      avatarUrl: '',
      githubUrl: '',
      role: 'Researcher',
      sector: 'general',
      initials: 'R',
      isProfileOpen: false,

      setDisplayName: (name) => set({ displayName: name, initials: getInitials(name) }),
      setEmail: (email) => set({ email }),
      setAvatarUrl: (url) => set({ avatarUrl: url }),
      setGithubUrl: (url) => set({ githubUrl: url }),
      setRole: (role) => set({ role }),
      setSector: (sector) => set({ sector }),
      openProfile: () => set({ isProfileOpen: true }),
      closeProfile: () => set({ isProfileOpen: false }),
    }),
    {
      name: 'are-user-profile',
      partialize: (state) => ({
        displayName: state.displayName,
        email: state.email,
        avatarUrl: state.avatarUrl,
        githubUrl: state.githubUrl,
        role: state.role,
        sector: state.sector,
        initials: state.initials,
      }),
    },
  ),
);
