/*
 * Tableau de bord sur mesure (administrateur) : rangées de 1, 2 ou 3 colonnes, droplets déplacés par
 * glisser-déposer (SortableJS, servi par le Core), disposition enregistrée pour tout le monde.
 * Gabarits : plugins_system/_dashboard.html et _dashboard_row_tools.html.
 */
(function () {
    'use strict';
    var root = document.getElementById('smo-dashboard');
    if (!root || !root.dataset.saveUrl || typeof Sortable === 'undefined') return;
    var rowsBox = root.querySelector('[data-smo-rows]');
    var template = root.querySelector('template[data-smo-row-template]');
    var editing = false;

    function rows() { return Array.prototype.filter.call(rowsBox.children, function (el) { return el.classList.contains('smo-row'); }); }
    function columns(row) { return Array.prototype.slice.call(row.querySelector('.smo-row-grid').children); }
    function drops(col) { return Array.prototype.filter.call(col.children, function (el) { return el.classList.contains('smo-drop'); }); }

    function makeSortable(col) {
        if (col.dataset.sortable) return;
        col.dataset.sortable = '1';
        Sortable.create(col, { group: 'smo-droplets', animation: 150, draggable: '.smo-drop', ghostClass: 'smo-ghost' });
    }

    function markCols(row) {
        row.querySelectorAll('[data-row="cols"]').forEach(function (btn) {
            btn.setAttribute('aria-pressed', btn.dataset.n === row.dataset.cols ? 'true' : 'false');
        });
    }

    // Nombre de colonnes d'une rangée : les droplets d'une colonne retirée passent dans la dernière gardée.
    function setCols(row, n) {
        var grid = row.querySelector('.smo-row-grid');
        var cols = columns(row);
        while (cols.length < n) {
            var col = document.createElement('div');
            col.className = 'smo-col flex flex-col gap-6 min-w-0';
            grid.appendChild(col);
            if (editing) makeSortable(col);
            cols.push(col);
        }
        while (cols.length > n) {
            var removed = cols.pop();
            var target = cols[cols.length - 1];
            drops(removed).forEach(function (d) { target.appendChild(d); });
            removed.remove();
        }
        grid.classList.remove('md:grid-cols-1', 'md:grid-cols-2', 'md:grid-cols-3');
        grid.classList.add('md:grid-cols-' + n);
        row.dataset.cols = String(n);
        markCols(row);
    }

    function addRow(n) {
        var row = template.content.firstElementChild.cloneNode(true);
        rowsBox.appendChild(row);
        setCols(row, n);
        columns(row).forEach(makeSortable);
        row.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }

    function deleteRow(row) {
        var all = rows();
        if (all.length < 2) { window.alert(root.dataset.msgLastRow); return; }
        var index = all.indexOf(row);
        var other = all[index > 0 ? index - 1 : index + 1];
        var target = columns(other)[0];
        columns(row).forEach(function (col) { drops(col).forEach(function (d) { target.appendChild(d); }); });
        row.remove();
    }

    function layout() {
        return {
            rows: rows().map(function (row) {
                return {
                    cols: parseInt(row.dataset.cols, 10),
                    cells: columns(row).map(function (col) { return drops(col).map(function (d) { return d.dataset.id; }); })
                };
            }).filter(function (row) { return row.cells.some(function (cell) { return cell.length; }); })
        };
    }

    function save(data) {
        var token = root.querySelector('input[name="csrfmiddlewaretoken"]');
        fetch(root.dataset.saveUrl, {
            method: 'POST', credentials: 'same-origin',
            headers: { 'Content-Type': 'application/json', 'X-CSRFToken': token ? token.value : '' },
            body: JSON.stringify(data)
        }).then(function (response) {
            if (!response.ok) throw new Error(response.status);
            window.location.reload();
        }).catch(function () { window.alert(root.dataset.msgError); });
    }

    root.addEventListener('click', function (event) {
        var btn = event.target.closest('button');
        if (!btn || !root.contains(btn)) return;
        var action = btn.dataset.smoDash;
        if (action === 'edit') {
            editing = true;
            root.classList.add('smo-editing');
            rows().forEach(function (row) { markCols(row); columns(row).forEach(makeSortable); });
        } else if (action === 'add') {
            addRow(parseInt(btn.dataset.n, 10));
        } else if (action === 'cancel') {
            window.location.reload();
        } else if (action === 'reset') {
            if (window.confirm(root.dataset.msgReset)) save({ rows: [] });
        } else if (action === 'save') {
            save(layout());
        } else if (btn.dataset.row) {
            var row = btn.closest('.smo-row');
            if (btn.dataset.row === 'cols') setCols(row, parseInt(btn.dataset.n, 10));
            else if (btn.dataset.row === 'up' && row.previousElementSibling) rowsBox.insertBefore(row, row.previousElementSibling);
            else if (btn.dataset.row === 'down' && row.nextElementSibling) rowsBox.insertBefore(row.nextElementSibling, row);
            else if (btn.dataset.row === 'delete') deleteRow(row);
        }
    });
})();
