/**
 * Lógica pura (sin OWL) para decidir qué filas del informe se ven.
 *
 * Cada fila trae del servidor ``index``, ``parent_index``, ``has_children`` e
 * ``is_zero``. Aquí se aplican, en el navegador y sin nuevas llamadas:
 * ocultar ceros, buscar, plegar ramas y ordenar por columna.
 */

const parentOf = (row) => row.parent_index ?? null;

function cellValue(row, columnIndex) {
  const value = row.cells[columnIndex]?.val;
  return typeof value === "number" ? value : 0;
}

/** Filas con importe (o con algún descendiente con importe), si se ocultan ceros. */
function nonZeroIndexes(body) {
  const keep = new Set();
  for (let i = body.length - 1; i >= 0; i--) {
    const row = body[i];
    if (!row.is_zero || keep.has(row.index)) {
      keep.add(row.index);
      if (parentOf(row) !== null) {
        keep.add(parentOf(row));
      }
    }
  }
  return keep;
}

/** Filas cuya etiqueta contiene la búsqueda, más sus ancestros. */
function searchIndexes(body, query) {
  const needle = query.trim().toLowerCase();
  const keep = new Set();
  for (const row of body) {
    if ((row.label || "").toLowerCase().includes(needle)) {
      let current = row;
      while (current && !keep.has(current.index)) {
        keep.add(current.index);
        current = parentOf(current) === null ? null : body[parentOf(current)];
      }
    }
  }
  return keep;
}

/** Ordena los hermanos de cada rama por la columna indicada y aplana el árbol. */
function sortTree(body, sort) {
  const children = new Map();
  for (const row of body) {
    const key = parentOf(row);
    if (!children.has(key)) {
      children.set(key, []);
    }
    children.get(key).push(row);
  }
  const direction = sort.direction === "desc" ? -1 : 1;
  const result = [];
  const walk = (parentIndex) => {
    const siblings = [...(children.get(parentIndex) || [])];
    // Los títulos sin importes conservan su posición respecto a MIS Builder.
    if (siblings.some((row) => row.cells.length)) {
      siblings.sort(
        (a, b) =>
          direction * (cellValue(a, sort.column) - cellValue(b, sort.column)) ||
          a.index - b.index
      );
    }
    for (const row of siblings) {
      result.push(row);
      walk(row.index);
    }
  };
  walk(null);
  return result;
}

/**
 * @param {Array} body filas del servidor
 * @param {Object} params {hideZero, search, folded:Set<number>, sort:{column,direction}|null}
 * @returns {Array} filas visibles, en orden
 */
export function getVisibleRows(body, {hideZero, search, folded, sort}) {
  let rows = sort ? sortTree(body, sort) : body;
  const allowed = new Set(rows.map((row) => row.index));
  if (hideZero) {
    const keep = nonZeroIndexes(body);
    for (const index of [...allowed]) {
      if (!keep.has(index)) {
        allowed.delete(index);
      }
    }
  }
  const searching = Boolean(search && search.trim());
  if (searching) {
    const keep = searchIndexes(body, search);
    for (const index of [...allowed]) {
      if (!keep.has(index)) {
        allowed.delete(index);
      }
    }
  }
  const hiddenByFold = (row) => {
    // Con una búsqueda activa se muestran las ramas aunque estén plegadas.
    if (searching) {
      return false;
    }
    let parent = parentOf(row);
    while (parent !== null) {
      if (folded.has(parent)) {
        return true;
      }
      parent = parentOf(body[parent]);
    }
    return false;
  };
  rows = rows.filter((row) => allowed.has(row.index) && !hiddenByFold(row));
  return rows;
}

/** Índice de la primera celda de cada columna de una fila de cabecera. */
export function headerColumnStarts(header) {
  let start = 0;
  return (header.cols || []).map((col) => {
    const current = start;
    start += col.colspan || 1;
    return current;
  });
}

// Importes en miles / millones: solo cambia el texto mostrado, no los datos.
const ROUNDING = {
  thousands: {divider: 1000, digits: 0},
  millions: {divider: 1000000, digits: 2},
};

/**
 * Texto de una celda con la unidad elegida. Solo se reescriben las cifras
 * "limpias" (número sin sufijo): los porcentajes y los textos se dejan tal cual.
 */
export function roundedCellText(cell, rounding, formatNumber) {
  const spec = ROUNDING[rounding];
  if (
    !spec ||
    typeof cell.val !== "number" ||
    !/^-?[\d.,\s\u00a0]+$/.test(cell.val_r || "")
  ) {
    return cell.val_r;
  }
  return formatNumber(cell.val / spec.divider, spec.digits);
}
