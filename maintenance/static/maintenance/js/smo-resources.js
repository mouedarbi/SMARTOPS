/*
 * Fichier : smo-resources.js
 * Projet : SMARTOPS (Core Application)
 * Auteur : Mohamed Ouedarbi
 * Description : Vue « ressources » pour FullCalendar 5 (cœur MIT) : une ligne par ressource
 *               (technicien) à gauche, le temps à l'horizontale, sur un jour ou une semaine.
 *               Écrite pour SMARTOPS avec l'API d'extension publique de FullCalendar
 *               (createPlugin, sliceEvents) ; n'utilise pas FullCalendar Scheduler.
 *
 * Usage :
 *   const planning = SmoResources.create(element, {
 *       resources: [{id: '3', title: 'Thomas Dubois'}],
 *       events: '/maintenance/api/events/?technicians=3,4',   // ou toute source FullCalendar
 *       initialDate: '2026-12-15', initialView: 'resourceDay', locale: 'fr',
 *       slotMinHour: 7, slotMaxHour: 20,
 *       labels: {day: 'Jour', week: 'Semaine', resource: 'Technicien', free: 'Libre', busy: 'Occupé', ...},
 *       selectable: true, selected: ['3'], onToggle: (id, checked) => {...},
 *   });
 *   planning.setHighlight(startDate, endDate, {overlapAllowed: false});
 *
 * Événements : `extendedProps.resourceId` (ou `resourceIds`, liste) désigne la ou les lignes.
 * `extendedProps.band = true` : bande pleine hauteur (absence, congé), comptée comme occupée.
 * `extendedProps.busy = false` : affiché, mais ne rend pas la ressource occupée (intervention terminée).
 */
(function () {
    'use strict';

    var DAY_MS = 86400000;

    /* FullCalendar range les dates en « marqueurs » : l'heure locale codée en UTC. */
    function toMarker(date) {
        return new Date(Date.UTC(date.getFullYear(), date.getMonth(), date.getDate(),
            date.getHours(), date.getMinutes(), date.getSeconds()));
    }

    function el(tag, className, text) {
        var node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined && text !== null) node.textContent = text;
        return node;
    }

    function pad(n) { return String(n).padStart(2, '0'); }

    function hhmm(marker) { return pad(marker.getUTCHours()) + ':' + pad(marker.getUTCMinutes()); }

    function resourceIdsOf(def) {
        var props = def.extendedProps || {};
        if (Array.isArray(props.resourceIds)) return props.resourceIds.map(String);
        if (props.resourceId !== undefined && props.resourceId !== null) return [String(props.resourceId)];
        return [];
    }

    function create(element, options) {
        var opts = Object.assign({
            resources: [],
            initialView: 'resourceDay',
            slotMinHour: 7,
            slotMaxHour: 20,
            selectable: false,
            selected: [],
            labels: {},
        }, options || {});
        var labels = Object.assign({
            day: 'Jour', week: 'Semaine', resource: '', free: '', busy: '', overlap: '', noResource: '',
        }, opts.labels);
        var state = {
            resources: opts.resources.map(function (r) { return Object.assign({}, r, {id: String(r.id)}); }),
            selected: new Set((opts.selected || []).map(String)),
            highlight: null,      // {start, end} en marqueurs
            overlapAllowed: false,
            lastProps: null,
        };
        var root = el('div', 'smo-res');

        /* Morceaux d'un intervalle, jour par jour, en position (0..1) sur la frise de la vue. */
        function pieces(start, end, rangeStart, days) {
            var hours = opts.slotMaxHour - opts.slotMinHour;
            var result = [];
            for (var d = 0; d < days; d++) {
                var dayStart = new Date(rangeStart.getTime() + d * DAY_MS + opts.slotMinHour * 3600000);
                var dayEnd = new Date(dayStart.getTime() + hours * 3600000);
                var s = Math.max(start.getTime(), dayStart.getTime());
                var e = Math.min(end.getTime(), dayEnd.getTime());
                if (e <= s) continue;
                var left = (d + (s - dayStart.getTime()) / (hours * 3600000)) / days;
                var width = ((e - s) / (hours * 3600000)) / days;
                result.push({left: left, width: width});
            }
            return result;
        }

        /* Position logique : la frise se lit de droite à gauche en arabe. */
        function place(node, piece) {
            node.style.insetInlineStart = (piece.left * 100) + '%';
            node.style.width = (piece.width * 100) + '%';
        }

        function dayLabel(marker, withWeekday) {
            var format = new Intl.DateTimeFormat(opts.locale || undefined, withWeekday
                ? {weekday: 'short', day: '2-digit', month: '2-digit', timeZone: 'UTC'}
                : {day: '2-digit', month: '2-digit', timeZone: 'UTC'});
            return format.format(marker).replace(/\u200f/g, '');  // marque arabe qui inverserait jour et mois
        }

        function draw() {
            var props = state.lastProps;
            root.textContent = '';
            if (!props) return;
            var range = props.dateProfile.currentRange;
            var rangeStart = range.start;
            var days = Math.max(1, Math.round((range.end - range.start) / DAY_MS));
            var hours = opts.slotMaxHour - opts.slotMinHour;
            root.classList.toggle('smo-res-week', days > 1);

            // Segments des événements chargés, rangés par ressource.
            var byResource = {};
            FullCalendar.sliceEvents(props, false).forEach(function (seg) {
                var instanceRange = seg.instance ? seg.instance.range : seg.range;
                resourceIdsOf(seg.def).forEach(function (id) {
                    (byResource[id] = byResource[id] || []).push({
                        def: seg.def, ui: seg.ui, start: instanceRange.start, end: instanceRange.end,
                    });
                });
            });

            // En-tête : jours (et heures sur un jour).
            var head = el('div', 'smo-res-head');
            head.appendChild(el('div', 'smo-res-corner', labels.resource));
            var scale = el('div', 'smo-res-scale');
            for (var d = 0; d < days; d++) {
                var dayMarker = new Date(rangeStart.getTime() + d * DAY_MS);
                var dayCell = el('div', 'smo-res-day', days > 1 ? dayLabel(dayMarker, true) : '');
                var weekday = dayMarker.getUTCDay();
                if (weekday === 0 || weekday === 6) dayCell.classList.add('smo-res-weekend');
                dayCell.style.width = (100 / days) + '%';
                if (days === 1) {
                    for (var h = opts.slotMinHour; h < opts.slotMaxHour; h++) {
                        var tick = el('span', 'smo-res-hour', pad(h) + ':00');
                        tick.style.insetInlineStart = ((h - opts.slotMinHour) / hours * 100) + '%';
                        dayCell.appendChild(tick);
                    }
                }
                scale.appendChild(dayCell);
            }
            head.appendChild(scale);
            root.appendChild(head);

            if (!state.resources.length) {
                root.appendChild(el('p', 'smo-res-empty', labels.noResource));
                return;
            }

            var gridSteps = days === 1 ? hours : days;
            var nowMarker = toMarker(new Date());
            state.resources.forEach(function (resource) {
                var row = el('div', 'smo-res-row');
                if (state.selected.has(resource.id)) row.classList.add('smo-res-selected');

                // Colonne de gauche : case (sélection), nom, disponibilité sur le créneau.
                var name = el('label', 'smo-res-name');
                if (opts.selectable) {
                    var box = el('input');
                    box.type = 'checkbox';
                    box.checked = state.selected.has(resource.id);
                    box.addEventListener('change', function () {
                        if (box.checked) state.selected.add(resource.id); else state.selected.delete(resource.id);
                        row.classList.toggle('smo-res-selected', box.checked);
                        if (opts.onToggle) opts.onToggle(resource.id, box.checked);
                    });
                    name.appendChild(box);
                }
                var text = el('span', 'smo-res-title', resource.title);
                if (resource.subtitle) text.appendChild(el('small', null, resource.subtitle));
                name.appendChild(text);

                var segs = byResource[resource.id] || [];
                if (state.highlight) {
                    var clash = segs.filter(function (seg) {
                        if ((seg.def.extendedProps || {}).busy === false) return false;
                        return seg.start < state.highlight.end && seg.end > state.highlight.start;
                    });
                    var status = el('span', 'smo-res-status');
                    if (clash.length) {
                        status.classList.add(state.overlapAllowed ? 'smo-res-overlap' : 'smo-res-busy');
                        status.textContent = state.overlapAllowed ? labels.overlap : labels.busy;
                        status.title = clash.map(function (seg) { return seg.def.title; }).join('\n');
                    } else {
                        status.classList.add('smo-res-free');
                        status.textContent = labels.free;
                    }
                    name.appendChild(status);
                }
                row.appendChild(name);

                // Frise : week-end, créneau surligné, bandes (absences), puis interventions.
                var track = el('div', 'smo-res-track');
                track.style.setProperty('--smo-res-steps', gridSteps);
                for (var day = 0; day < days; day++) {
                    var wd = new Date(rangeStart.getTime() + day * DAY_MS).getUTCDay();
                    if (wd === 0 || wd === 6) {
                        var weekend = el('div', 'smo-res-weekend-bg');
                        place(weekend, {left: day / days, width: 1 / days});
                        track.appendChild(weekend);
                    }
                }
                if (state.highlight) {
                    pieces(state.highlight.start, state.highlight.end, rangeStart, days).forEach(function (piece) {
                        var band = el('div', 'smo-res-highlight');
                        place(band, piece);
                        track.appendChild(band);
                    });
                }
                segs.forEach(function (seg) {
                    var props = seg.def.extendedProps || {};
                    var isBand = !!props.band;
                    pieces(seg.start, seg.end, rangeStart, days).forEach(function (piece) {
                        var bar = el(seg.def.url ? 'a' : 'div', isBand ? 'smo-res-band' : 'smo-res-event');
                        (seg.ui.classNames || []).forEach(function (c) { bar.classList.add(c); });
                        if (seg.def.url) { bar.href = seg.def.url; bar.target = '_blank'; }
                        place(bar, piece);
                        bar.title = hhmm(seg.start) + ' – ' + hhmm(seg.end) + '  ' + seg.def.title;
                        if (!isBand) {
                            bar.appendChild(el('span', 'smo-res-event-time', hhmm(seg.start)));
                            bar.appendChild(el('span', 'smo-res-event-title', seg.def.title));
                        } else {
                            bar.appendChild(el('span', 'smo-res-event-title', seg.def.title));
                        }
                        track.appendChild(bar);
                    });
                });
                if (nowMarker >= range.start && nowMarker < range.end) {
                    pieces(nowMarker, new Date(nowMarker.getTime() + 60000), rangeStart, days).forEach(function (piece) {
                        var line = el('div', 'smo-res-now');
                        line.style.insetInlineStart = (piece.left * 100) + '%';
                        track.appendChild(line);
                    });
                }
                row.appendChild(track);
                root.appendChild(row);
            });
        }

        function render(props) {
            state.lastProps = props;
            draw();
            return {domNodes: [root]};
        }

        var plugin = FullCalendar.createPlugin({
            views: {
                resourceDay: {duration: {days: 1}, buttonText: labels.day, content: render},
                resourceWeek: {duration: {weeks: 1}, buttonText: labels.week, content: render},
            },
        });

        var calendar = new FullCalendar.Calendar(element, Object.assign({
            plugins: [plugin],
            initialView: opts.initialView,
            initialDate: opts.initialDate,
            locale: opts.locale,
            height: 'auto',
            headerToolbar: {left: 'prev,next today', center: 'title', right: 'resourceDay,resourceWeek'},
            events: opts.events,
        }, opts.calendarOptions || {}));
        calendar.render();

        return {
            calendar: calendar,
            /* Créneau à vérifier (dates locales) : bande sur toutes les lignes, libre / occupé à côté des noms. */
            setHighlight: function (start, end, settings) {
                state.highlight = start && end ? {start: toMarker(start), end: toMarker(end)} : null;
                state.overlapAllowed = !!(settings && settings.overlapAllowed);
                draw();
            },
            setSelected: function (ids) {
                state.selected = new Set((ids || []).map(String));
                draw();
            },
            setResources: function (resources) {
                state.resources = resources.map(function (r) { return Object.assign({}, r, {id: String(r.id)}); });
                draw();
            },
            setEvents: function (source) {
                calendar.getEventSources().forEach(function (s) { s.remove(); });
                calendar.addEventSource(source);
            },
            gotoDate: function (date) { calendar.gotoDate(date); },
            refetch: function () { calendar.refetchEvents(); },
        };
    }

    window.SmoResources = {create: create};
})();
