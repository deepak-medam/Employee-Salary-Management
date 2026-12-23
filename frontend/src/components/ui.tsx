// Generic UI building blocks shared by every page.
import { useEffect, useRef, useState, type ButtonHTMLAttributes, type FormEvent, type ReactNode } from "react";
import type { UseQueryResult } from "@tanstack/react-query";
import {
  AlertCircle,
  ArrowUpDown,
  CheckCircle2,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Inbox,
  RefreshCw,
  SlidersHorizontal,
  X,
} from "lucide-react";
import { ApiError, type Page, type Reference } from "../lib/api";
import { integer, pretty } from "../lib/format";

// --- Async state ------------------------------------------------------------------------------

/** Busy and error state for a user-triggered async action (form submit, download…). */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  async function run<T>(task: () => Promise<T>): Promise<T | undefined> {
    setBusy(true);
    setError(null);
    try {
      return await task();
    } catch (failure) {
      setError(failure);
      return undefined;
    } finally {
      setBusy(false);
    }
  }
  return { busy, error, run };
}

/** A page number that goes back to 1 whenever ``resetKey`` changes (new filters, another tab…). */
export function usePage(resetKey: string) {
  const [state, setState] = useState({ key: resetKey, page: 1 });
  const page = state.key === resetKey ? state.page : 1;
  return [page, (next: number) => setState({ key: resetKey, page: next })] as const;
}

/** Renders a query's loading and error states, then its data. */
export function QueryView<T>({
  query,
  label,
  children,
}: {
  query: UseQueryResult<T>;
  label?: string;
  children: (data: T) => ReactNode;
}) {
  if (query.isPending) return <Loading label={label} />;
  if (query.isError) return <ErrorBox error={query.error} retry={() => query.refetch()} />;
  return <>{children(query.data)}</>;
}

export function Loading({ label = "Loading…" }: { label?: string }) {
  return (
    <div className="loading">
      <span className="spinner" aria-hidden="true" />
      <span>{label}</span>
    </div>
  );
}

export function ErrorBox({ error, retry }: { error: unknown; retry?: () => void }) {
  if (!error) return null;
  const message = error instanceof Error ? error.message : String(error);
  const stale = error instanceof ApiError && error.code === "STALE_REVISION";
  return (
    <div role="alert" className="error-box">
      <AlertCircle size={19} />
      <div>
        <strong>{stale ? "Data has changed" : message}</strong>
        {stale && <div>{message} Review the latest values before trying again.</div>}
        {error instanceof ApiError && error.details.length > 0 && (
          <ul>
            {error.details.map((detail, i) => (
              <li key={i}>
                {detail.field ? detail.field + ": " : ""}
                {pretty(detail.code)}
              </li>
            ))}
          </ul>
        )}
      </div>
      {retry && (
        <button type="button" className="icon-button" onClick={retry} title="Retry" aria-label="Retry">
          <RefreshCw size={17} />
        </button>
      )}
    </div>
  );
}

export function Empty({
  title = "No records found",
  text = "Try changing your filters.",
  action,
}: {
  title?: string;
  text?: string;
  action?: ReactNode;
}) {
  return (
    <div className="empty">
      <div className="empty-icon">
        <Inbox size={25} />
      </div>
      <h3>{title}</h3>
      <p>{text}</p>
      {action}
    </div>
  );
}

// --- Layout ------------------------------------------------------------------------------------

export function Panel({
  children,
  className = "",
  title,
  subtitle,
  action,
}: {
  children: ReactNode;
  className?: string;
  title?: ReactNode;
  subtitle?: string;
  action?: ReactNode;
}) {
  return (
    <section className={"panel " + className}>
      {title && (
        <div className="panel-head">
          <div>
            <h2>{title}</h2>
            {subtitle && <p>{subtitle}</p>}
          </div>
          {action && <div className="panel-actions">{action}</div>}
        </div>
      )}
      {children}
    </section>
  );
}

/** The bar above a page's content: filters on the left, actions on the right. */
export function Toolbar({
  children,
  filterLabel,
  actions,
  className = "",
}: {
  children: ReactNode;
  filterLabel?: string;
  actions?: ReactNode;
  className?: string;
}) {
  return (
    <div className={"page-toolbar " + className}>
      <div className="toolbar-fields" role={filterLabel ? "group" : undefined} aria-label={filterLabel}>
        {filterLabel && <SlidersHorizontal size={17} className="filter-icon" aria-hidden="true" />}
        <div className="toolbar-inputs">{children}</div>
      </div>
      {actions && <div className="toolbar-actions">{actions}</div>}
    </div>
  );
}

export function Tabs<K extends string>({
  tabs,
  value,
  onChange,
  className = "",
  label,
}: {
  tabs: readonly (readonly [K, string])[];
  value: K;
  onChange: (key: K) => void;
  className?: string;
  label?: string;
}) {
  return (
    <div className={"tabs " + className} role="group" aria-label={label}>
      {tabs.map(([key, text]) => (
        <button
          key={key}
          type="button"
          className={value === key ? "active" : ""}
          aria-pressed={value === key}
          onClick={() => onChange(key)}
        >
          {text}
        </button>
      ))}
    </div>
  );
}

// --- Controls ----------------------------------------------------------------------------------

export function Btn({
  children,
  icon,
  secondary = false,
  small = false,
  className = "",
  type = "button",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { icon?: ReactNode; secondary?: boolean; small?: boolean }) {
  const variant = secondary ? "btn-secondary" : "btn-primary";
  return (
    <button type={type} className={`btn ${variant} ${small ? "btn-small" : ""} ${className}`} {...props}>
      {icon}
      {children}
    </button>
  );
}

export function SortButton({
  children,
  active,
  onClick,
}: {
  children: ReactNode;
  active?: boolean;
  onClick: () => void;
}) {
  return (
    <button type="button" className={"sort-button " + (active ? "active" : "")} onClick={onClick}>
      {children}
      <ArrowUpDown size={13} />
    </button>
  );
}

export function Field({
  label,
  children,
  hint,
  wide = false,
}: {
  label: string;
  children: ReactNode;
  hint?: string;
  wide?: boolean;
}) {
  return (
    <label className={"field" + (wide ? " wide" : "")}>
      <span>{label}</span>
      {children}
      {hint && <small>{hint}</small>}
    </label>
  );
}

export function Select({ children, ...props }: React.SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <span className="select-wrap">
      <select {...props}>{children}</select>
      <ChevronDown size={15} />
    </span>
  );
}

/** A select of countries, departments, titles or grades. Archived entries are offered only with
 * ``includeArchived`` (for filtering history), but the selected one is always shown. */
export function RefSelect({
  items,
  placeholder = "Select…",
  includeArchived = false,
  ...props
}: React.SelectHTMLAttributes<HTMLSelectElement> & {
  items?: Reference[];
  placeholder?: string;
  includeArchived?: boolean;
}) {
  return (
    <Select {...props}>
      <option value="">{placeholder}</option>
      {items
        ?.filter((item) => item.active || includeArchived || (item.id || item.code) === props.value)
        .map((item) => (
          <option value={item.id || item.code} key={item.id || item.code}>
            {item.name}
            {item.id ? "" : ` (${item.code})`}
            {item.active ? "" : " · archived"}
          </option>
        ))}
    </Select>
  );
}

const tagTones: Record<string, string> = {
  active: "positive",
  within: "positive",
  below: "warning",
  unavailable: "warning",
  above: "danger",
};

export function Tag({ value, children }: { value: string; children?: ReactNode }) {
  return (
    <span className={"tag " + (tagTones[value] ?? "neutral")}>
      <span className="status-dot" />
      {children || pretty(value)}
    </span>
  );
}

// --- Tables ------------------------------------------------------------------------------------

export type TableColumn<T> = {
  id: string;
  label: ReactNode;
  cell: (row: T) => ReactNode;
  className?: string;
};

export function DataTable<T>({
  rows,
  columns,
  onRow,
  emptyTitle,
  emptyText,
}: {
  rows: T[];
  columns: TableColumn<T>[];
  onRow?: (row: T) => void;
  emptyTitle?: string;
  emptyText?: string;
}) {
  return (
    <div className="table-scroll">
      <table className="data-table">
        <thead>
          <tr>
            {columns.map((column) => (
              <th key={column.id}>{column.label}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={index} onClick={onRow && (() => onRow(row))} className={onRow ? "clickable" : ""}>
              {columns.map((column) => (
                <td key={column.id} className={column.className}>
                  {column.cell(row)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {!rows.length && <Empty title={emptyTitle} text={emptyText} />}
    </div>
  );
}

export function Pager<T>({
  data,
  onPage,
  onSize,
}: {
  data: Page<T>;
  onPage: (page: number) => void;
  onSize?: (size: number) => void;
}) {
  const end = Math.min(data.page * data.page_size, data.total);
  const start = data.total ? (data.page - 1) * data.page_size + 1 : 0;
  return (
    <div className="pagination">
      <span>
        Showing {integer(start)}–{integer(end)} of {integer(data.total)}
      </span>
      <div>
        {onSize && (
          <Select aria-label="Rows per page" value={data.page_size} onChange={(e) => onSize(Number(e.target.value))}>
            {[10, 25, 50, 100].map((n) => (
              <option key={n} value={n}>
                {n} / page
              </option>
            ))}
          </Select>
        )}
        <button
          type="button"
          className="icon-button"
          aria-label="Previous page"
          disabled={data.page <= 1}
          onClick={() => onPage(data.page - 1)}
        >
          <ChevronLeft size={19} />
        </button>
        <span>Page {data.page}</span>
        <button
          type="button"
          className="icon-button"
          aria-label="Next page"
          disabled={end >= data.total}
          onClick={() => onPage(data.page + 1)}
        >
          <ChevronRight size={19} />
        </button>
      </div>
    </div>
  );
}

// --- Dialogs and notifications -----------------------------------------------------------------

/** A modal form. Escape or a click on the backdrop cancels, unless it is submitting. ``canSubmit``
 * turns the submit button off while the form explains why it cannot be saved. */
export function FormDialog({
  title,
  description,
  children,
  onClose,
  onSubmit,
  submitting,
  error,
  submitText = "Save changes",
  canSubmit = true,
  wide = false,
}: {
  title: string;
  description?: string;
  children: ReactNode;
  onClose: () => void;
  onSubmit: (e: FormEvent<HTMLFormElement>) => void;
  submitting?: boolean;
  error?: unknown;
  submitText?: string;
  canSubmit?: boolean;
  wide?: boolean;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => dialog.current?.showModal(), []);
  const cancel = () => !submitting && onClose();
  return (
    <dialog
      ref={dialog}
      className={"dialog" + (wide ? " wide" : "")}
      aria-label={title}
      onCancel={(e) => {
        e.preventDefault();
        cancel();
      }}
      onClick={(e) => e.target === dialog.current && cancel()}
    >
      <form onSubmit={onSubmit}>
        <header className="dialog-title">
          <div>
            <h2>{title}</h2>
            {description && <p>{description}</p>}
          </div>
          <button
            type="button"
            className="icon-button"
            aria-label="Close dialog"
            onClick={onClose}
            disabled={submitting}
          >
            <X size={21} />
          </button>
        </header>
        <div className="dialog-body">
          {children}
          <ErrorBox error={error} />
        </div>
        <footer className="dialog-actions">
          <Btn secondary onClick={onClose} disabled={submitting}>
            Cancel
          </Btn>
          <Btn type="submit" disabled={submitting || !canSubmit}>
            {submitting ? (
              <>
                <span className="spinner small" aria-hidden="true" /> Saving…
              </>
            ) : (
              submitText
            )}
          </Btn>
        </footer>
      </form>
    </dialog>
  );
}

/** A transient confirmation message. Render ``element`` once; call ``notify`` to show it. */
export function useToast() {
  const [message, setMessage] = useState("");
  useEffect(() => {
    if (!message) return;
    const timer = setTimeout(() => setMessage(""), 4500);
    return () => clearTimeout(timer);
  }, [message]);
  return {
    notify: setMessage,
    element: message && (
      <div className="toast" role="status">
        <CheckCircle2 size={19} />
        <span>{message}</span>
        <button type="button" aria-label="Dismiss" onClick={() => setMessage("")}>
          <X size={16} />
        </button>
      </div>
    ),
  };
}

export function Logo() {
  return (
    <div className="brand">
      <span className="brand-mark">
        <span />
        <span />
        <span />
      </span>
      <span>
        acme<span className="brand-period">.</span>
        <small>COMPENSATION</small>
      </span>
    </div>
  );
}
