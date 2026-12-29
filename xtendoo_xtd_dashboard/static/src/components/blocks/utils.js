import { user } from "@web/core/user";

const pad2 = (n) => String(n).padStart(2, "0");

// Las fechas se calculan en hora local. Nunca toISOString(): convierte a UTC y,
// en zonas con desfase positivo (España), la medianoche cae en el día anterior.
export const toLocalDate = (d) => `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;

export function formatCurrency(amount, currencyCode) {
    const locale = (user.lang || "es_ES").replace("_", "-");
    return new Intl.NumberFormat(locale, { style: "currency", currency: currencyCode || "EUR" }).format(amount || 0);
}

export function cssVar(el, name, fallback) {
    return getComputedStyle(el || document.documentElement).getPropertyValue(name).trim() || fallback;
}
