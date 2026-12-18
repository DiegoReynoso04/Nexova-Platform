// Reglas estáticas sobre el código de producción del backoffice (incidentes,
// proveedores, gestor de incidencias e inventario; uis/backoffice/CLAUDE.md): `unknown` solo en services/normalizers.ts, nunca
// `any` ni aserciones de tipo, y ninguna API que lea el archivo, persista datos
// o conserve errores originales. Se analiza el código sin comentarios.

import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { describe, test } from 'node:test';

const APP_ROOT = new URL('../', import.meta.url);
// Todo el código de producción de la app (TS/TSX), incluidos componentes y páginas.
const PRODUCTION_DIRS = ['app', 'components', 'hooks', 'lib', 'services', 'types'];
const PRODUCTION_FILES = PRODUCTION_DIRS.flatMap((dir) =>
  readdirSync(new URL(`${dir}/`, APP_ROOT), { recursive: true })
    .map((entry) => `${dir}/${String(entry).replaceAll('\\', '/')}`)
    .filter((path) => /\.tsx?$/.test(path))
).sort();
const UNKNOWN_ALLOWED_IN = 'services/normalizers.ts';
// Único punto que serializa JSON de salida: los cuerpos de POST/PATCH del
// directorio de proveedores, construidos campo a campo por el servicio.
const JSON_STRINGIFY_ALLOWED_IN = 'lib/api-client.ts';
// AUTH-02: el JWT se guarda en localStorage (exigido por el ticket). Única
// excepción a "sin persistencia en el navegador"; documentada en CLAUDE.md.
const LOCAL_STORAGE_ALLOWED_IN = 'lib/auth-token.ts';

function codeWithoutComments(relativePath) {
  return readFileSync(new URL(relativePath, APP_ROOT), 'utf8')
    .replace(/\/\*[\s\S]*?\*\//g, '')
    .replace(/(^|\s)\/\/.*$/gm, '$1');
}

const FORBIDDEN = [
  ['any', /\bany\b/],
  ['type assertion (as)', /\bas\s+(?!const\b)[A-Za-z_{[(]/],
  ['console.', /\bconsole\./],
  ['FileReader', /\bFileReader\b/],
  ['.text()', /\.text\(\)/],
  ['arrayBuffer(', /arrayBuffer\(/],
  ['sessionStorage', /\bsessionStorage\b/],
  ['indexedDB', /\bindexedDB\b/],
  ['customer_email', /customer_email/],
  ['cause', /\bcause\b/],
  ['originalError', /originalError/],
];

describe('código de producción', () => {
  test('incluye la vista de incidentes y sus piezas', () => {
    for (const file of ['app/incidents/page.tsx', 'components/incidents/incident-analysis-view.tsx', 'hooks/use-incident-analysis.ts']) {
      assert.ok(PRODUCTION_FILES.includes(file), file);
    }
  });

  // #infra-40: el único proxy permitido hacia la API es el rewrite /backend de
  // next.config.ts, que reenvía el cuerpo sin leerlo. Un Route Handler o un
  // Server Action haría pasar los datos (p. ej. el CSV de /incidents) por código
  // propio en el servidor de Next.
  test('sin Route Handlers ni Server Actions', () => {
    const appEntries = readdirSync(new URL('app/', APP_ROOT), { recursive: true }).map((entry) =>
      String(entry).replaceAll('\\', '/')
    );
    const routeHandlers = appEntries.filter((path) => /(^|\/)route\.[cm]?[jt]sx?$/.test(path));
    assert.deepEqual(routeHandlers, []);
    for (const file of PRODUCTION_FILES) {
      assert.doesNotMatch(codeWithoutComments(file), /['"]use server['"]/, file);
    }
  });

  test('incluye el directorio de proveedores y sus piezas', () => {
    for (const file of [
      'app/suppliers/page.tsx',
      'components/suppliers/supplier-directory-view.tsx',
      'hooks/use-supplier-directory.ts',
      'services/suppliers.service.ts',
    ]) {
      assert.ok(PRODUCTION_FILES.includes(file), file);
    }
  });

  test('incluye el gestor de incidencias y sus piezas', () => {
    for (const file of [
      'app/incident-manager/page.tsx',
      'app/incident-manager/new/page.tsx',
      'components/incident-manager/incident-board-view.tsx',
      'components/incident-manager/incident-form-view.tsx',
      'hooks/use-incident-board.ts',
      'hooks/use-incident-form.ts',
      'hooks/use-incident-summary.ts',
      'services/incident-manager.service.ts',
      'types/incident-manager.ts',
    ]) {
      assert.ok(PRODUCTION_FILES.includes(file), file);
    }
  });

  test('incluye la integración del inventario (Hito 5)', () => {
    for (const file of [
      'lib/inventory-api-client.ts',
      'lib/inventory-routes.ts',
      'services/inventory.service.ts',
      'types/inventory.ts',
    ]) {
      assert.ok(PRODUCTION_FILES.includes(file), file);
    }
  });

  test('el inventario usa su propio cliente, sin reserva a NEXT_PUBLIC_API_URL', () => {
    const client = codeWithoutComments('lib/inventory-api-client.ts');
    assert.match(client, /process\.env\.NEXT_PUBLIC_INVENTORY_API_URL/);
    assert.doesNotMatch(client, /NEXT_PUBLIC_API_URL/);
    const service = codeWithoutComments('services/inventory.service.ts');
    assert.match(service, /inventoryApiClient/);
    assert.doesNotMatch(service, /\bapiClient\b/);
    // Ningún otro módulo nombra las rutas de la API: el servicio lo centraliza.
    // lib/inventory-routes.ts se excluye: las páginas del brief se llaman igual
    // que las rutas de la API, pero son rutas de navegación, no peticiones. Por
    // lo mismo se ignora el argumento de `PageProps<'…'>`/`LayoutProps<'…'>`:
    // es el tipo de ruta que genera Next para las props de una página, no una URL.
    // types/telemetry.ts también: son las plantillas de ruta del contrato de
    // telemetría (event-schemas.json), que nunca se piden.
    const allowed = ['services/inventory.service.ts', 'lib/inventory-routes.ts', 'types/telemetry.ts'];
    for (const file of PRODUCTION_FILES.filter((path) => !allowed.includes(path))) {
      const code = codeWithoutComments(file).replace(/\b(PageProps|LayoutProps)<'[^']*'>/g, '$1<>');
      assert.doesNotMatch(code, /['`]\/inventory\/(products|orders)['`/]/, file);
    }
  });

  test('incluye la página de activos del inventario y su navegación (F2)', () => {
    for (const file of [
      'app/inventory/layout.tsx',
      'app/inventory/page.tsx',
      'app/inventory/products/page.tsx',
      'components/inventory/asset-list-view.tsx',
      'components/inventory/asset-table.tsx',
      'components/inventory/inventory-error.tsx',
      'components/inventory/inventory-nav.tsx',
      'components/inventory/stock-level-badge.tsx',
      'hooks/use-inventory-assets.ts',
      'lib/inventory-error-copy.ts',
      'lib/stock-level.ts',
    ]) {
      assert.ok(PRODUCTION_FILES.includes(file), file);
    }
  });

  test('las páginas del inventario son Server Components; sus vistas, Client Components que solo usan hooks', () => {
    for (const file of PRODUCTION_FILES.filter((path) => path.startsWith('app/inventory/'))) {
      assert.doesNotMatch(codeWithoutComments(file), /^'use client';/, `${file} debe ser Server Component`);
    }
    assert.match(codeWithoutComments('app/inventory/products/page.tsx'), /export const metadata/);
    for (const file of PRODUCTION_FILES.filter((path) => /^components\/inventory\/.+-view\.tsx$/.test(path))) {
      const code = codeWithoutComments(file);
      assert.match(code, /^'use client';/, `${file} debe ser Client Component`);
      assert.match(code, /from '@\/hooks\/use-inventory-/, `${file} sin su hook`);
    }
    for (const file of PRODUCTION_FILES.filter((path) => path.startsWith('components/inventory/') || path.startsWith('app/inventory/'))) {
      assert.doesNotMatch(codeWithoutComments(file), /services\/inventory\.service/, `${file} llama al servicio sin pasar por su hook`);
    }
  });

  test('/inventory redirige a Activos y el layout lleva la subnavegación', () => {
    const index = codeWithoutComments('app/inventory/page.tsx');
    assert.match(index, /import \{ redirect \} from 'next\/navigation'/);
    assert.match(index, /redirect\(INVENTORY_PRODUCTS_PATH\)/);
    assert.match(codeWithoutComments('app/inventory/layout.tsx'), /<InventoryNav \/>/);
    const nav = codeWithoutComments('components/inventory/inventory-nav.tsx');
    for (const label of ['Activos', 'Entrada de activos', 'Salida de activos', 'Historial']) {
      assert.match(nav, new RegExp(`label: '${label}'`), label);
    }
    assert.match(nav, /<NavLink /);
  });

  test('la cabecera lleva un solo enlace «Inventario», activo en todo /inventory', () => {
    const header = codeWithoutComments('components/auth/account-nav.tsx');
    assert.match(header, /<NavLink href=\{INVENTORY_PRODUCTS_PATH\} activePrefix=\{INVENTORY_PATH\}>\s*Inventario\s*<\/NavLink>/);
    assert.equal((header.match(/INVENTORY_[A-Z_]+_PATH\}/g) ?? []).length, 1);
    assert.doesNotMatch(header, /Entrada de activos|Salida de activos|Historial/);
  });

  // H1 (AUDIT.md): mientras se valida la sesión, la cabecera reserva el hueco de
  // la navegación con sesión. Ese hueco no lleva enlaces: Next precarga los
  // <Link> visibles y el HTML sin sesión no debe contener rutas protegidas.
  test('la navegación reservada de la cabecera es invisible, inerte y sin enlaces', () => {
    const header = codeWithoutComments('components/auth/account-nav.tsx');
    const reserved = header.match(/if \(mode === 'reserved'\) \{([\s\S]*?)\n  \}/);
    assert.ok(reserved, 'rama reservada');
    assert.match(reserved[1], /<div aria-hidden="true" inert className=\{`invisible /);
    assert.match(reserved[1], /<SessionLinks placeholder \/>/);
    assert.doesNotMatch(reserved[1], /<(NavLink|Link|a)\b|href=/);

    const navLink = codeWithoutComments('components/ui/nav-link.tsx');
    assert.match(navLink, /if \(placeholder\) return <span className=\{className\}>\{children\}<\/span>;/);
  });

  test('cada fila de activos enlaza a registrar una entrada y una salida de ese activo', () => {
    const table = codeWithoutComments('components/inventory/asset-table.tsx');
    assert.match(table, /href=\{inboundOrderHref\(asset\.id\)\}[^>]*>\s*Registrar entrada/);
    assert.match(table, /href=\{outboundOrderHref\(asset\.id\)\}[^>]*>\s*Registrar salida/);
    for (const column of ['Nombre', 'SKU', 'Categoría', 'Oficina', 'Stock actual']) {
      assert.match(table, new RegExp(`>${column}</th>`), column);
    }
    assert.match(table, /<StockLevelBadge currentStock=\{asset\.current_stock\} \/>/);
  });

  test('incluye la entrada de activos y sus piezas (F3)', () => {
    for (const file of [
      'app/inventory/orders/inbound/page.tsx',
      'components/inventory/asset-select.tsx',
      'components/inventory/field-messages.tsx',
      'components/inventory/inbound-form-view.tsx',
      'components/inventory/inbound-form.tsx',
      'components/inventory/read-only-field.tsx',
      'hooks/use-inbound-form.ts',
      'lib/asset-preselection.ts',
      'lib/inventory-form-errors.ts',
    ]) {
      assert.ok(PRODUCTION_FILES.includes(file), file);
    }
  });

  test('el selector de activo muestra «nombre — SKU (oficina)», nunca el id', () => {
    const select = codeWithoutComments('components/inventory/asset-select.tsx');
    assert.match(select, /<option key=\{asset\.id\} value=\{String\(asset\.id\)\}>\s*\{assetOptionLabel\(asset\)\}\s*<\/option>/);
    // Ningún texto visible de una opción menciona un id.
    const options = [...select.matchAll(/<option\b[^>]*>([^<]*)<\/option>/g)];
    assert.ok(options.length >= 4, 'opciones del selector');
    for (const [, text] of options) assert.doesNotMatch(text, /\bid\b/i, text);
    const preselection = codeWithoutComments('lib/asset-preselection.ts');
    const label = preselection.slice(preselection.indexOf('export function assetOptionLabel'));
    assert.match(label, /^export function assetOptionLabel\(asset: Pick<Asset, 'name' \| 'sku' \| 'office'>\): string \{\s*return `\$\{asset\.name\} — \$\{asset\.sku\} \(\$\{asset\.office\}\)`;/);
  });

  test('la vista de entrada solo usa sus hooks; ni fetch ni cliente HTTP en las piezas del inventario', () => {
    const view = codeWithoutComments('components/inventory/inbound-form-view.tsx');
    assert.match(view, /from '@\/hooks\/use-inbound-form'/);
    assert.match(view, /from '@\/hooks\/use-inventory-assets'/);
    for (const file of PRODUCTION_FILES.filter((path) => path.startsWith('components/inventory/') || path.startsWith('app/inventory/'))) {
      const code = codeWithoutComments(file);
      assert.doesNotMatch(code, /\bfetch\b/, `${file} hace HTTP`);
      assert.doesNotMatch(code, /lib\/(inventory-)?api-client/, `${file} usa el cliente HTTP`);
    }
    const hook = codeWithoutComments('hooks/use-inbound-form.ts');
    assert.match(hook, /from '@\/services\/inventory\.service'/);
    assert.doesNotMatch(hook, /\bfetch\b|inventory-api-client|inventoryApiClient/);
  });

  test('entrada: oficina del activo en solo lectura, botón con carga y formulario limpio con formKey', () => {
    const form = codeWithoutComments('components/inventory/inbound-form.tsx');
    // La oficina es un valor de solo lectura (<output>), no un control editable.
    assert.match(
      form,
      /<ReadOnlyField\s+id="inbound-office"\s+label="Oficina"\s+value=\{selected\?\.office \?\? null\}\s+placeholder="Se toma del activo elegido"\s+help="La oficina receptora es la del activo[^"]*"/
    );
    assert.doesNotMatch(form, /id="inbound-office"[^>]*onChange|<input\s+id="inbound-office"/);
    const readOnly = codeWithoutComments('components/inventory/read-only-field.tsx');
    assert.match(readOnly, /<label htmlFor=\{id\}/);
    assert.match(readOnly, /<output id=\{id\}/);
    assert.doesNotMatch(readOnly, /<input|<select|<textarea|\bborder\b|onChange/);
    assert.match(form, /asset: selected === null \? null : \{ id: selected\.id, office: selected\.office, category: selected\.category \}/);
    assert.match(form, /<Button type="submit" isLoading=\{isSubmitting\}>/);
    const view = codeWithoutComments('components/inventory/inbound-form-view.tsx');
    assert.match(view, /<InboundForm\s+key=\{`\$\{formKey\}-\$\{preselection\.status\}`\}/);
    // Tras el éxito, el formulario limpio conserva el activo de la URL.
    assert.match(view, /initialAssetId=\{formInitialAssetId\(preselection\)\}/);
  });

  test('incluye la salida de activos y sus piezas (F4)', () => {
    for (const file of [
      'app/inventory/orders/outbound/page.tsx',
      'components/inventory/outbound-form-view.tsx',
      'components/inventory/outbound-form.tsx',
      'hooks/use-outbound-form.ts',
      'lib/stock-check.ts',
    ]) {
      assert.ok(PRODUCTION_FILES.includes(file), file);
    }
  });

  test('salida: la vista solo usa sus hooks y elige el activo de la URL, también tras el éxito', () => {
    const view = codeWithoutComments('components/inventory/outbound-form-view.tsx');
    assert.match(view, /from '@\/hooks\/use-outbound-form'/);
    assert.match(view, /from '@\/hooks\/use-inventory-assets'/);
    assert.match(view, /const initialAssetId = formInitialAssetId\(preselection\);/);
    assert.match(view, /if \(initialAssetId !== null\) selectAsset\(initialAssetId\);/);
    assert.match(view, /submitOutbound\(values, initialAssetId\)/);
    assert.match(view, /<OutboundForm\s+key=\{formKey\}/);
    const hook = codeWithoutComments('hooks/use-outbound-form.ts');
    assert.match(hook, /from '@\/services\/inventory\.service'/);
    assert.doesNotMatch(hook, /\bfetch\b|inventory-api-client|inventoryApiClient/);
  });

  test('salida: selector compartido, Stock actual antes que Cantidad y la oficina en solo lectura', () => {
    const form = codeWithoutComments('components/inventory/outbound-form.tsx');
    assert.match(form, /<AssetSelect\s+id="outbound-asset"/);
    assert.doesNotMatch(form, /<option\b/);
    const order = ['id="outbound-asset"', 'id="outbound-stock"', 'id="outbound-office"', 'Tipo de salida *', 'id="outbound-assigned-to"', 'id="outbound-quantity"'];
    const positions = order.map((marker) => form.indexOf(marker));
    assert.ok(positions.every((position) => position >= 0), String(positions));
    assert.deepEqual([...positions].sort((a, b) => a - b), positions, 'orden de los campos');
    assert.match(form, /<ReadOnlyField\s+id="outbound-stock"\s+label="Stock actual"/);
    assert.match(
      form,
      /<ReadOnlyField\s+id="outbound-office"\s+label="Oficina"\s+value=\{selected\?\.office \?\? null\}\s+placeholder="Se toma del activo elegido"/
    );
    assert.doesNotMatch(form, /<input\s+id="outbound-(office|stock)"/);
    // Se envía la oficina del activo elegido.
    assert.match(form, /outboundFormValues\(selected === null \? null : \{ id: selected\.id, office: selected\.office, category: selected\.category \}/);
  });

  test('salida: Cantidad espera al stock, advertencia sin bloqueo y el 400 de stock bajo Cantidad', () => {
    const form = codeWithoutComments('components/inventory/outbound-form.tsx');
    assert.match(form, /disabled=\{isSubmitting \|\| !quantityEnabled\(stock\)\}/);
    assert.match(form, /<div id="outbound-quantity-warning" aria-live="polite">/);
    assert.match(form, /Consultando stock…/);
    assert.match(form, /No se pudo consultar el stock/);
    assert.match(form, /<FieldMessages id="outbound-quantity-messages" messages=\{quantityMessages\} alert=\{error\?\.kind === 'api_error'\} \/>/);
    assert.match(codeWithoutComments('components/inventory/field-messages.tsx'), /role=\{alert \? 'alert' : undefined\}/);
    // La advertencia nunca decide si se envía.
    const submit = form.slice(form.indexOf('function handleSubmit'), form.indexOf('const summaryRef'));
    assert.doesNotMatch(submit, /showWarning|exceedsStock|currentStock/);
    // «Asignado a» solo existe con una asignación.
    assert.match(form, /\{exitType === 'allocation' && \(\s*<div className="flex flex-col gap-1">\s*<label htmlFor="outbound-assigned-to"/);
    assert.match(form, /value: 'allocation', label: 'Asignación'/);
    assert.match(form, /value: 'consumption', label: 'Consumo'/);
    assert.match(form, /<Button type="submit" isLoading=\{isSubmitting\}>/);
  });

  test('incluye el historial del inventario y sus piezas (F5)', () => {
    for (const file of [
      'app/inventory/orders/page.tsx',
      'components/inventory/order-history-view.tsx',
      'components/inventory/order-table.tsx',
      'components/inventory/order-type-badge.tsx',
      'hooks/use-inventory-orders.ts',
      'lib/order-format.ts',
    ]) {
      assert.ok(PRODUCTION_FILES.includes(file), file);
    }
    assert.match(codeWithoutComments('app/inventory/orders/page.tsx'), /export const metadata/);
  });

  test('historial: la vista solo usa su hook y nadie hace fetch', () => {
    const view = codeWithoutComments('components/inventory/order-history-view.tsx');
    assert.match(view, /'use client'/);
    assert.match(view, /from '@\/hooks\/use-inventory-orders'/);
    assert.match(view, /<OrderTable orders=\{orders\} \/>/);
    assert.match(view, /Todavía no hay entradas ni salidas\./);
    assert.match(view, /<InventoryError error=\{load\.error\} \/>[\s\S]*Reintentar/);
    for (const file of ['components/inventory/order-history-view.tsx', 'components/inventory/order-table.tsx', 'components/inventory/order-type-badge.tsx']) {
      assert.doesNotMatch(codeWithoutComments(file), /\bfetch\b|lib\/(inventory-)?api-client|inventoryApiClient/, file);
    }
    // El hook solo toma de lib/api-client.ts el tipo de error de la cancelación (como los de F2–F4).
    assert.doesNotMatch(codeWithoutComments('hooks/use-inventory-orders.ts'), /\bfetch\b|inventory-api-client|inventoryApiClient/);
    assert.match(codeWithoutComments('hooks/use-inventory-orders.ts'), /import \{ InventoryServiceError, listOrders \} from '@\/services\/inventory\.service';/);
  });

  test('historial: las columnas del brief (nombre, cantidad, tipo, fecha y user_uuid)', () => {
    const table = codeWithoutComments('components/inventory/order-table.tsx');
    for (const column of ['Tipo', 'Activo', 'Cantidad', 'Oficina', 'Detalle', 'Fecha', 'Usuario']) {
      assert.match(table, new RegExp(`>${column}</th>`), column);
    }
    assert.match(table, /<OrderTypeBadge type=\{order\.type\} \/>/);
    assert.match(table, /\{order\.asset\.name\}/);
    assert.match(table, /\{order\.asset\.sku\}/);
    assert.match(table, /\{order\.quantity\}/);
    assert.match(table, /\{orderDetail\(order\)\}/);
    // La fecha legible, con el ISO completo en el atributo dateTime.
    assert.match(table, /<time dateTime=\{order\.created_at\}>\{formatOrderDate\(order\.created_at\)\}<\/time>/);
    assert.equal((table.match(/order\.created_at/g) ?? []).length, 2);
    // El user_uuid completo, en monoespaciada y sin desbordar.
    assert.match(table, /<td className="[^"]*\bfont-mono\b[^"]*\bbreak-all\b[^"]*">\{order\.user_uuid\}<\/td>/);
    assert.match(table, /<TableScroll framed>/);
    const badge = codeWithoutComments('components/inventory/order-type-badge.tsx');
    assert.match(badge, /<span aria-hidden="true">\{icon\}<\/span>\s*\{label\}/);
    const classes = badge.match(/inbound: '([^']+)',\s*outbound: '([^']+)'/);
    assert.ok(classes, 'colores por tipo');
    assert.notEqual(classes[1], classes[2], 'entrada y salida con el mismo color');
  });

  test('historial: de solo lectura, sin acciones de editar ni borrar', () => {
    for (const file of ['components/inventory/order-history-view.tsx', 'components/inventory/order-table.tsx', 'components/inventory/order-type-badge.tsx']) {
      const code = codeWithoutComments(file);
      assert.doesNotMatch(code, /\b(Editar|Borrar|Eliminar|Modificar)\b/i, file);
      assert.doesNotMatch(code, /\b(delete|patch|put)\w*\(/i, file);
      assert.doesNotMatch(code, /<(input|select|textarea|form)\b/, file);
    }
    const table = codeWithoutComments('components/inventory/order-table.tsx');
    assert.doesNotMatch(table, /<Button\b|<button\b|<Link\b|<a\b|onClick/);
    // El único botón de la vista es «Reintentar».
    const view = codeWithoutComments('components/inventory/order-history-view.tsx');
    assert.equal((view.match(/<Button\b/g) ?? []).length, 1);
  });

  test('la UI del inventario usa el vocabulario del CONTEXT («activos», no «productos»)', () => {
    for (const file of PRODUCTION_FILES.filter((path) => path.startsWith('components/inventory/') || path.startsWith('app/inventory/'))) {
      assert.doesNotMatch(codeWithoutComments(file), /\b[Pp]roductos?\b/, file);
    }
  });

  test('las vistas del gestor son Client Components y sus páginas, Server Components', () => {
    for (const file of ['components/incident-manager/incident-board-view.tsx', 'components/incident-manager/incident-form-view.tsx']) {
      assert.match(codeWithoutComments(file), /^'use client';/, file);
    }
    for (const file of ['app/incident-manager/page.tsx', 'app/incident-manager/new/page.tsx']) {
      const code = codeWithoutComments(file);
      assert.doesNotMatch(code, /'use client'/, file);
      assert.match(code, /export const metadata/, file);
    }
  });

  test('el gestor nunca lee el message de los errores de la API', () => {
    const normalizers = codeWithoutComments('services/normalizers.ts');
    const errorParser = normalizers.slice(normalizers.indexOf('export function normalizeIncidentApiError'));
    assert.ok(errorParser.length > 0);
    assert.doesNotMatch(errorParser, /message/);
  });

  test('el reporte técnico (/telemetry): capas y solo métricas técnicas', () => {
    for (const file of [
      'app/telemetry/page.tsx',
      'components/telemetry/telemetry-report-view.tsx',
      'hooks/use-telemetry-report.ts',
      'services/telemetry-report.service.ts',
      'lib/telemetry-report-format.ts',
      'types/telemetry-report.ts',
    ]) {
      assert.ok(codeWithoutComments(file).length > 0, file);
    }
    const view = codeWithoutComments('components/telemetry/telemetry-report-view.tsx');
    assert.match(codeWithoutComments('app/telemetry/page.tsx'), /<TelemetryReportView \/>/);
    assert.doesNotMatch(codeWithoutComments('app/telemetry/page.tsx'), /'use client'/);
    assert.match(view, /'use client'/);
    assert.match(view, /useTelemetryReport/);
    assert.doesNotMatch(view, /services\/telemetry-report|lib\/api-client/);
    assert.match(view, /period\.from/);
    assert.match(codeWithoutComments('components/auth/account-nav.tsx'), /href="\/telemetry"/);
    for (const file of ['components/telemetry/telemetry-report-view.tsx', 'types/telemetry-report.ts']) {
      assert.doesNotMatch(codeWithoutComments(file), /user_id|session_id|event_id|office|quantity|currency|unit_cost|supplier_key/, file);
    }
  });

  test('el analizador (/incidents) sigue siendo una vista aparte', () => {
    assert.ok(PRODUCTION_FILES.includes('app/incidents/page.tsx'));
    for (const file of PRODUCTION_FILES.filter((path) => path.includes('incident-manager'))) {
      assert.doesNotMatch(codeWithoutComments(file), /use-incident-analysis|incidents\.service/, file);
    }
  });

  // Un elemento `position: absolute` (p. ej. `sr-only`) dentro de un contenedor
  // con overflow que no es su bloque contenedor no queda recortado y ensancha la
  // página: en /incident-manager provocaba scroll horizontal a 375 px. Todo
  // contenedor `overflow-x-auto` de components/ debe llevar `relative`.
  // Excepciones pendientes: ninguna desde R1 (AUDIT.md), que llevó las tablas
  // de /suppliers y /incidents a components/ui/table-scroll.tsx. Si alguna
  // vuelve a aparecer, se añade aquí con su motivo.
  const OVERFLOW_WITHOUT_RELATIVE_PENDING = [];
  const TABLE_SCROLL = 'components/ui/table-scroll.tsx';
  const TABLES_WITH_SCROLL = [
    'components/incident-manager/incident-table.tsx',
    'components/incidents/distribution-table.tsx',
    'components/incidents/invalid-breakdown-table.tsx',
    'components/incidents/satisfaction-panel.tsx',
    'components/inventory/asset-table.tsx',
    'components/inventory/order-table.tsx',
    'components/suppliers/supplier-table.tsx',
  ];

  test('todo contenedor overflow-x-auto de components/ lleva relative', () => {
    const containers = PRODUCTION_FILES.filter((file) => file.startsWith('components/')).flatMap((file) =>
      [...codeWithoutComments(file).matchAll(/className=(?:"([^"]*)"|\{`([^`]*)`\})/g)]
        .map((match) => match[1] ?? match[2])
        .filter((classes) => /(^|\s)overflow-x-auto(\s|$)/.test(classes))
        .map((classes) => ({ file, relative: /(^|\s)relative(\s|$)/.test(classes) }))
    );
    assert.ok(containers.some((item) => item.file === TABLE_SCROLL));
    for (const { file, relative } of containers) {
      const pending = OVERFLOW_WITHOUT_RELATIVE_PENDING.includes(file);
      assert.equal(relative, !pending, pending ? `${file} ya lleva relative: quítalo de la lista de pendientes` : `${file}: overflow-x-auto sin relative`);
    }
    for (const file of OVERFLOW_WITHOUT_RELATIVE_PENDING) {
      assert.ok(containers.some((item) => item.file === file), `${file} ya no tiene overflow-x-auto: quítalo de la lista`);
    }
  });

  // R1 (AUDIT.md): el contenedor con scroll de las tablas vive en un único
  // componente, así que la regla del `relative` no se puede volver a olvidar.
  test('el scroll horizontal de las tablas solo está en components/ui/table-scroll.tsx', () => {
    const withOverflow = PRODUCTION_FILES.filter((file) => /(^|[\s"`])overflow-x-auto(\s|["`]|$)/m.test(codeWithoutComments(file)));
    assert.deepEqual(withOverflow, [TABLE_SCROLL]);
    for (const file of TABLES_WITH_SCROLL) {
      const code = codeWithoutComments(file);
      assert.match(code, /import \{ TableScroll \} from '@\/components\/ui\/table-scroll';/, file);
      assert.match(code, /<TableScroll\b[^>]*>[\s\S]*<table\b[\s\S]*<\/table>\s*<\/TableScroll>/, file);
    }
  });

  // B1 de la auditoría de gestión de errores: límites de error de Next 16.
  const ERROR_BOUNDARIES = ['app/error.tsx', 'app/global-error.tsx'];
  const BOUNDARY_FILES = [...ERROR_BOUNDARIES, 'app/not-found.tsx'];

  test('existen los límites de error y la página no encontrada, sin consola ni datos del error', () => {
    for (const file of BOUNDARY_FILES) {
      assert.ok(PRODUCTION_FILES.includes(file), file);
      const code = codeWithoutComments(file);
      assert.doesNotMatch(code, /\bconsole\./, `${file} usa console`);
      assert.doesNotMatch(code, /\berror\s*[.[]/, `${file} lee el error (message, digest, stack…)`);
      assert.doesNotMatch(code, /\.(message|digest|stack)\b/, `${file} muestra message, digest o stack`);
      assert.match(code, /href=\{HOME_PATH\}/, `${file} sin enlace a la página principal`);
    }
    for (const file of ERROR_BOUNDARIES) {
      const code = codeWithoutComments(file);
      assert.match(code, /^'use client';/, `${file} debe ser Client Component`);
      assert.match(code, /onClick=\{\(\) => retry\(\)\}/, `${file} sin «Reintentar» con retry()`);
      assert.match(code, /Reintentar/, file);
    }
    const globalError = codeWithoutComments('app/global-error.tsx');
    assert.match(globalError, /<html\b/);
    assert.match(globalError, /<body\b/);
    // No lo envuelven el layout raíz ni la sesión: no puede depender de ellos.
    assert.doesNotMatch(globalError, /session-provider|auth-guard|useSession|account-nav/);
  });

  // B2: el usuario no ve detalles técnicos (variables de entorno, rutas del
  // repositorio ni códigos HTTP entre paréntesis) en ningún texto de la UI.
  test('ningún texto de components/ ni app/ muestra detalles técnicos', () => {
    for (const file of PRODUCTION_FILES.filter((path) => path.startsWith('components/') || path.startsWith('app/'))) {
      const code = codeWithoutComments(file);
      for (const [name, pattern] of [
        ['NEXT_PUBLIC_', /NEXT_PUBLIC_/],
        ['services/api', /services\/api/],
        ['código HTTP entre paréntesis', /\([1-5]\d\d\)/],
      ]) {
        assert.equal(pattern.test(code), false, `${file} muestra ${name}`);
      }
    }
  });

  test('incluye las vistas de contraseña (AUTH-03)', () => {
    for (const file of [
      'app/forgot-password/page.tsx',
      'app/reset-password/page.tsx',
      'app/account/change-password/page.tsx',
      'components/auth/forgot-password-view.tsx',
      'components/auth/reset-password-view.tsx',
      'components/auth/change-password-view.tsx',
    ]) {
      assert.ok(PRODUCTION_FILES.includes(file), file);
    }
  });

  test('incluye las vistas y piezas de autenticación (AUTH-02)', () => {
    for (const file of [
      'app/login/page.tsx',
      'app/register/page.tsx',
      'app/account/profile/page.tsx',
      'components/auth/auth-guard.tsx',
      'hooks/use-auth-session.ts',
      'lib/auth-token.ts',
      'services/auth.service.ts',
    ]) {
      assert.ok(PRODUCTION_FILES.includes(file), file);
    }
  });

  test('localStorage solo aparece en lib/auth-token.ts (token de sesión)', () => {
    for (const file of PRODUCTION_FILES) {
      const usesLocalStorage = /\blocalStorage\b/.test(codeWithoutComments(file));
      assert.equal(usesLocalStorage, file === LOCAL_STORAGE_ALLOWED_IN, file);
    }
  });

  test('la cabecera Authorization solo se construye en lib/api-client.ts', () => {
    for (const file of PRODUCTION_FILES) {
      const setsAuthorization = /\bAuthorization\b|\bBearer\b/.test(codeWithoutComments(file));
      assert.equal(setsAuthorization, file === 'lib/api-client.ts', file);
    }
  });

  test('JSON.stringify solo aparece en lib/api-client.ts', () => {
    for (const file of PRODUCTION_FILES) {
      const stringifies = /JSON\.stringify/.test(codeWithoutComments(file));
      assert.equal(stringifies, file === JSON_STRINGIFY_ALLOWED_IN, file);
    }
  });

  test('la UI no puede eliminar proveedores (sin DELETE ni borrado en el cliente)', () => {
    // types/telemetry.ts: `DELETE` es un valor del enum `http_method` del
    // contrato de telemetría, no una petición.
    for (const file of PRODUCTION_FILES.filter((path) => path !== 'types/telemetry.ts')) {
      const code = codeWithoutComments(file);
      assert.equal(/['"]DELETE['"]/.test(code), false, `${file} issues DELETE`);
      assert.equal(/deleteSupplier|removeSupplier|Eliminar/i.test(code), false, `${file} exposes deletion`);
    }
  });

  for (const file of PRODUCTION_FILES) {
    test(`${file} no usa construcciones prohibidas`, () => {
      const code = codeWithoutComments(file);
      for (const [name, pattern] of FORBIDDEN) {
        assert.equal(pattern.test(code), false, `${file} contains ${name}`);
      }
    });
  }

  test('unknown solo aparece en services/normalizers.ts', () => {
    for (const file of PRODUCTION_FILES) {
      const hasUnknown = /\bunknown\b/.test(codeWithoutComments(file));
      assert.equal(hasUnknown, file === UNKNOWN_ALLOWED_IN, file);
    }
  });

  test('lib/api-client.ts no contiene unknown ni any', () => {
    const code = codeWithoutComments('lib/api-client.ts');
    assert.equal(/\bunknown\b/.test(code), false);
    assert.equal(/\bany\b/.test(code), false);
  });

  test('el único fetch de red está en lib/api-client.ts', () => {
    for (const file of PRODUCTION_FILES) {
      const callsFetch = /\bfetch\(/.test(codeWithoutComments(file));
      assert.equal(callsFetch, file === 'lib/api-client.ts', file);
    }
  });

  // Ticket de captura de telemetría (docs/telemetry/capture-analysis.md, C9):
  // el beacon también es transporte, así que vive junto al único fetch, y el
  // cliente de la telemetría solo lo usa el TelemetryService. Todo el tracking
  // pasa por `track()` de lib/telemetry.ts.
  test('sendBeacon solo en lib/api-client.ts y el cliente de telemetría solo en lib/telemetry.ts', () => {
    for (const file of PRODUCTION_FILES) {
      const code = codeWithoutComments(file);
      assert.equal(/\bsendBeacon\b/.test(code), file === 'lib/api-client.ts', `${file} usa sendBeacon`);
      const usesClient = /telemetry-api-client|telemetryApiClient/.test(code);
      assert.equal(usesClient, ['lib/telemetry.ts', 'lib/telemetry-api-client.ts'].includes(file), `${file} usa el cliente de telemetría`);
    }
  });

  test('page_not_found_viewed sale una vez por montaje, también con StrictMode', () => {
    // React ejecuta los efectos dos veces en `next dev`: sin la guarda, un 404 da dos eventos.
    const tracker = codeWithoutComments('components/telemetry/not-found-tracker.tsx');
    const guard = tracker.indexOf('if (recorded.current) return;');
    const mark = tracker.indexOf('recorded.current = true;');
    const emit = tracker.indexOf("track('page_not_found_viewed'");
    assert.match(tracker, /const recorded = useRef\(false\);/);
    assert.ok(guard !== -1 && guard < mark && mark < emit, 'la guarda va antes del track');
  });

  test('la telemetría no guarda nada en el navegador ni registra en consola', () => {
    for (const file of ['lib/telemetry.ts', 'lib/telemetry-api-client.ts', 'lib/session-identity.ts', 'types/telemetry.ts']) {
      const code = codeWithoutComments(file);
      assert.doesNotMatch(code, /\b(localStorage|sessionStorage|indexedDB|console)\b|document\.cookie/, file);
    }
  });

  // Ticket de caching, D6 (docs/caching-analysis.md): el formulario de alta y
  // las métricas del análisis van en su propio chunk. Un import estático en
  // cualquier otro archivo lo devolvería al chunk de la ruta.
  test('carga diferida: formulario de alta y métricas del análisis solo con next/dynamic y alto reservado', () => {
    const lazy = [
      ['components/suppliers/supplier-directory-view.tsx', 'supplier-create-form', 'SupplierCreateForm', 'CreateFormPlaceholder'],
      ['components/incidents/incident-analysis-view.tsx', 'incident-results', 'IncidentResults', 'ResultsPlaceholder'],
    ];
    for (const [view, module, component, placeholder] of lazy) {
      const code = codeWithoutComments(view);
      assert.match(code, /import dynamic from 'next\/dynamic';/, view);
      assert.match(code, new RegExp(`import\\('\\./${module}'\\)`), view);
      assert.match(code, new RegExp(`const ${component} = dynamic\\(`), view);
      assert.match(code, new RegExp(`loading: ${placeholder}`), view);
      assert.match(code, /aria-busy="true" className="min-h-\[\d+px\]/, view);
      for (const file of PRODUCTION_FILES) {
        assert.doesNotMatch(codeWithoutComments(file), new RegExp(`from '[^']*/?${module}'`), `${file} importa ${module} de forma estática`);
      }
    }
  });
  // Reporte semanal (/reporting): el servicio centraliza las rutas de la API, la vista pasa por sus
  // hooks, y nada técnico (códigos, centinela, fase de la corrida) llega a la pantalla.
  test('el reporte semanal: rutas de la API solo en su servicio y vista sin saltarse los hooks', () => {
    for (const file of [
      'app/reporting/page.tsx',
      'components/reporting/weekly-performance-view.tsx',
      'components/reporting/kpi-block.tsx',
      'components/reporting/office-comparison.tsx',
      'components/reporting/week-picker.tsx',
      'components/reporting/data-freshness.tsx',
      'hooks/use-weekly-performance.ts',
      'hooks/use-pipeline-freshness.ts',
      'services/reporting.service.ts',
      'lib/reporting-format.ts',
      'lib/reporting-routes.ts',
      'types/reporting.ts',
    ]) {
      assert.ok(PRODUCTION_FILES.includes(file), file);
    }
    // La ruta `/reporting` de la navegación (lib/reporting-routes.ts) no es una petición: se excluye.
    const allowed = ['services/reporting.service.ts', 'lib/reporting-routes.ts'];
    for (const file of PRODUCTION_FILES.filter((path) => !allowed.includes(path))) {
      const code = codeWithoutComments(file).replace(/\b(PageProps|LayoutProps)<'[^']*'>/g, '$1<>');
      assert.doesNotMatch(code, /['`]\/reporting\/(weekly-office-program-performance|pipeline-runs)/, file);
    }
    assert.match(codeWithoutComments('app/reporting/page.tsx'), /export const metadata/);
    assert.doesNotMatch(codeWithoutComments('app/reporting/page.tsx'), /['"]use client['"]/);
    assert.match(codeWithoutComments('components/reporting/weekly-performance-view.tsx'), /from '@\/hooks\/use-weekly-performance'/);
    assert.match(codeWithoutComments('components/reporting/data-freshness.tsx'), /from '@\/hooks\/use-pipeline-freshness'/);
    for (const file of PRODUCTION_FILES.filter((path) => path.startsWith('components/reporting/') || path.startsWith('app/reporting/'))) {
      assert.doesNotMatch(codeWithoutComments(file), /services\/reporting\.service/, `${file} llama al servicio sin pasar por su hook`);
    }
  });

  // Base de conocimiento (/knowledge, Hito 7): la ruta de la API solo en su servicio, la vista pasa por su
  // hook, la respuesta se pinta como texto (nunca HTML) y no hay telemetría propia (no está en el contrato).
  test('la base de conocimiento: ruta de la API solo en su servicio, vista por su hook y respuesta como texto', () => {
    for (const file of [
      'app/knowledge/page.tsx',
      'components/knowledge/knowledge-query-view.tsx',
      'hooks/use-knowledge-query.ts',
      'services/knowledge.service.ts',
      'lib/knowledge-format.ts',
      'lib/knowledge-routes.ts',
      'types/knowledge.ts',
    ]) {
      assert.ok(PRODUCTION_FILES.includes(file), file);
    }
    for (const file of PRODUCTION_FILES.filter((path) => path !== 'services/knowledge.service.ts')) {
      assert.doesNotMatch(codeWithoutComments(file), /['\x60]\/knowledge\/query/, file);
    }
    assert.match(codeWithoutComments('app/knowledge/page.tsx'), /export const metadata/);
    assert.doesNotMatch(codeWithoutComments('app/knowledge/page.tsx'), /['"]use client['"]/);
    const view = codeWithoutComments('components/knowledge/knowledge-query-view.tsx');
    assert.match(view, /from '@\/hooks\/use-knowledge-query'/);
    assert.doesNotMatch(view, /services\/knowledge\.service|dangerouslySetInnerHTML|innerHTML|\.detail\b/);
    assert.match(view, /whitespace-pre-wrap/);
    for (const file of PRODUCTION_FILES.filter((path) => path.includes('knowledge'))) {
      assert.doesNotMatch(codeWithoutComments(file), /\btrack\(|lib\/telemetry'|localStorage|sessionStorage/, file);
    }
  });

  // Recepción de RFPs (/rfp, Hito 9): la ruta de la API solo en su servicio, las vistas pasan por su hook,
  // lo que viene del documento o del modelo se pinta como texto y ningún responsable está escrito aquí.
  test('la recepción de RFPs: ruta de la API solo en su servicio, vistas por su hook y todo como texto', () => {
    const files = PRODUCTION_FILES.filter((path) => /(^|\/)(use-)?rfp([/.-]|$)/.test(path));
    for (const file of [
      'app/rfp/page.tsx',
      'app/rfp/[ticketId]/page.tsx',
      'components/rfp/rfp-inbox-view.tsx',
      'components/rfp/rfp-ticket-view.tsx',
      'hooks/use-rfp-inbox.ts',
      'hooks/use-rfp-ticket.ts',
      'services/rfp.service.ts',
      'types/rfp.ts',
    ]) {
      assert.ok(files.includes(file), file);
    }
    for (const file of PRODUCTION_FILES.filter((path) => path !== 'services/rfp.service.ts')) {
      assert.doesNotMatch(codeWithoutComments(file), /\/rfp\/tickets/, file);
    }
    for (const file of files) {
      const code = codeWithoutComments(file);
      assert.doesNotMatch(code, /dangerouslySetInnerHTML|innerHTML|\btrack\(|lib\/telemetry'|localStorage/, file);
      assert.doesNotMatch(code, /Javier Almeida|Elena Vargas|Roberto Díaz/, file);
      if (file.startsWith('components/') || file.startsWith('app/')) {
        assert.doesNotMatch(code, /services\/rfp\.service|lib\/api-client/, file);
      }
      if (file.startsWith('app/')) assert.doesNotMatch(code, /['"]use client['"]/, file);
    }
    assert.match(codeWithoutComments('components/auth/account-nav.tsx'), /<NavLink href=\{RFP_PATH\}/);
  });

  test('el reporte semanal no muestra el centinela, la fase ni la clase de error de la corrida', () => {
    // `_unassigned` solo existe como constante tipada (types/reporting.ts); la pantalla dice «Sin programa asignado».
    const withSentinel = PRODUCTION_FILES.filter((file) => /['"`]_unassigned['"`]/.test(codeWithoutComments(file)));
    assert.deepEqual(withSentinel, ['types/reporting.ts']);
    for (const file of PRODUCTION_FILES.filter((path) => path.startsWith('components/reporting/') || path === 'lib/reporting-format.ts')) {
      assert.doesNotMatch(codeWithoutComments(file), /error_class|\.phase\b|rows_upserted|duplicates_collapsed|\.quality\b/, file);
    }
    const normalizers = codeWithoutComments('services/normalizers.ts');
    const runNormalizer = normalizers.slice(normalizers.indexOf('export function normalizePipelineRun'));
    assert.doesNotMatch(runNormalizer, /error_class|'phase'|requested_by/);
  });
});
