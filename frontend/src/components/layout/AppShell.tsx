import { useId, useState } from 'react'
import { NavLink, Outlet } from 'react-router'
import { useAuth } from '../../lib/authContext'
import { Button } from '../ui/Button'
import { Icon } from '../ui/Icon'
import { Avatar, BrandMark } from '../ui/Misc'
import { visibleMenu } from './menu'

// App shell from the approved prototype: left menu + top bar + content.
// Desktop (1280 px and wider): full menu. Tablet (768 to 1279 px): icon rail.
// Mobile (below 768 px): the menu opens from the Menu button.
export function AppShell() {
  const { user, branch, can } = useAuth()
  const [open, setOpen] = useState(false)
  const sideId = useId()
  const close = () => setOpen(false)

  const groups = visibleMenu(can, import.meta.env.DEV)
  if (!user) return null

  return (
    <div className="flex min-h-screen flex-col md:flex-row">
      <a
        href="#content"
        className="absolute -left-[9999px] z-50 rounded-control bg-card px-3 py-2 focus:left-3 focus:top-3"
      >
        Skip to content
      </a>
      <nav
        id={sideId}
        aria-label="Main menu"
        className={`${open ? 'block' : 'hidden'} w-full flex-none overflow-y-auto border-b border-line bg-card px-3 pt-4 pb-6 md:sticky md:top-0 md:block md:h-screen md:w-[76px] md:border-r md:border-b-0 md:px-2.5 xl:w-[236px] xl:px-3`}
      >
        <NavLink to="/" onClick={close} className="flex items-center gap-2.5 px-2 pt-1 pb-3.5 text-text no-underline md:justify-center xl:justify-start">
          <BrandMark />
          <span className="md:hidden xl:inline">
            <b className="block text-[14.5px]">Renew Aesthetics</b>
            <span className="text-[12px] text-muted">{branch ? `${branch.name} · ${branch.code}` : 'No branch'}</span>
          </span>
        </NavLink>
        {groups.map((g) => (
          <div key={g.title || 'main'} className="mt-3.5">
            {g.title ? (
              <p className="mx-2 mt-0 mb-1 text-[11.5px] font-semibold tracking-[.05em] text-faint uppercase md:hidden xl:block">
                {g.title}
              </p>
            ) : null}
            {g.items.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.to === '/'}
                title={item.label}
                onClick={close}
                className={({ isActive }) =>
                  `relative flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[14px] no-underline transition-colors md:justify-center md:p-2.5 xl:justify-start xl:px-2.5 xl:py-2 ${
                    isActive
                      ? 'bg-accent-soft font-semibold text-accent-dark before:absolute before:top-2 before:bottom-2 before:-left-3 before:w-[3px] before:rounded-r before:bg-accent md:before:-left-2.5 xl:before:-left-3'
                      : 'text-grey hover:bg-bg'
                  }`
                }
              >
                <Icon name={item.icon} />
                <span className="md:sr-only xl:not-sr-only">{item.label}</span>
              </NavLink>
            ))}
          </div>
        ))}
      </nav>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-10 flex flex-wrap items-center gap-3 border-b border-line bg-card px-4 py-2.5 md:px-7">
          <Button
            size="sm"
            icon="menu"
            className="md:hidden"
            aria-controls={sideId}
            aria-expanded={open}
            onClick={() => setOpen((v) => !v)}
          >
            Menu
          </Button>
          <div className="ml-auto flex items-center gap-3 text-[13px] text-muted">
            <BranchPicker />
            <UserMenu />
          </div>
        </header>
        <main id="content" tabIndex={-1} className="flex flex-col gap-[18px] p-4 pb-10 outline-none md:px-7 md:pt-[22px]">
          {user.must_change_password ? <PasswordNotice /> : null}
          <Outlet />
        </main>
      </div>
    </div>
  )
}

function BranchPicker() {
  const { user, branch, setBranch } = useAuth()
  const id = useId()
  if (!user || user.branches.length < 2) return null
  return (
    <span className="flex items-center gap-1.5">
      <label htmlFor={id} className="hidden md:inline">
        Branch
      </label>
      <select
        id={id}
        value={branch?.id ?? ''}
        onChange={(e) => setBranch(Number(e.target.value))}
        className="h-[34px] rounded-control border border-accent bg-accent-soft px-2 font-semibold text-accent-dark"
      >
        {user.branches.map((b) => (
          <option key={b.id} value={b.id}>
            {b.name} · {b.code}
          </option>
        ))}
      </select>
    </span>
  )
}

function UserMenu() {
  const { user, signOut } = useAuth()
  const [busy, setBusy] = useState(false)
  if (!user) return null
  return (
    <>
      <Avatar name={user.full_name} />
      <span className="hidden max-w-[220px] truncate md:inline">{user.full_name}</span>
      <Button
        size="sm"
        variant="ghost"
        icon="logout"
        busy={busy}
        aria-label="Sign out"
        onClick={async () => {
          setBusy(true)
          await signOut()
        }}
      >
        <span aria-hidden="true" className="hidden md:inline">
          Sign out
        </span>
      </Button>
    </>
  )
}

function PasswordNotice() {
  return (
    <div className="rounded-[10px] bg-amber-bg px-3.5 py-3 text-[13px] text-[#5c3a0b]">
      Please change your password. An administrator has asked for a new one at your next sign-in.
      {/* STUB(F-02): link to the change-password screen, built with user management. */}
    </div>
  )
}
