/* Stockfolio progressive enhancement: sortable tables, sector filter, error focus.
   Every page works without this file; it only adds convenience. */
(function () {
  "use strict";

  function cellValue(row, index) {
    var cell = row.cells[index];
    if (!cell) {
      return "";
    }
    var value = cell.getAttribute("data-value");
    return value === null ? cell.textContent.trim() : value;
  }

  function compareValues(a, b, type) {
    if (type === "number") {
      var x = parseFloat(a);
      var y = parseFloat(b);
      if (isNaN(x)) { x = -Infinity; }
      if (isNaN(y)) { y = -Infinity; }
      return x - y;
    }
    return a.localeCompare(b, undefined, { sensitivity: "base", numeric: true });
  }

  function statusFor(table) {
    return document.querySelector('[data-filter-status="' + table.id + '"]');
  }

  function visibleCount(table) {
    var rows = table.tBodies[0].rows;
    var count = 0;
    for (var i = 0; i < rows.length; i += 1) {
      if (!rows[i].hidden) { count += 1; }
    }
    return count;
  }

  function describe(table, extra) {
    var status = statusFor(table);
    if (!status) {
      return;
    }
    var total = table.tBodies[0].rows.length;
    var shown = visibleCount(table);
    var text = shown === total ? "Showing all " + total + " stocks." : "Showing " + shown + " of " + total + " stocks.";
    status.textContent = extra ? text + " " + extra : text;
  }

  function sortTable(table, index, type, direction) {
    var body = table.tBodies[0];
    var rows = Array.prototype.slice.call(body.rows);
    var sign = direction === "ascending" ? 1 : -1;
    rows.sort(function (rowA, rowB) {
      return sign * compareValues(cellValue(rowA, index), cellValue(rowB, index), type);
    });
    rows.forEach(function (row) { body.appendChild(row); });
  }

  function makeSortable(table) {
    var headers = Array.prototype.slice.call(table.tHead.rows[0].cells);
    headers.forEach(function (th, index) {
      var type = th.getAttribute("data-sort");
      if (!type) {
        return;
      }
      var label = th.textContent.trim();
      var button = document.createElement("button");
      button.type = "button";
      button.className = "sort-button";
      while (th.firstChild) {
        button.appendChild(th.firstChild);
      }
      th.appendChild(button);

      button.addEventListener("click", function () {
        var current = th.getAttribute("aria-sort");
        var direction;
        if (current === "ascending") {
          direction = "descending";
        } else if (current === "descending") {
          direction = "ascending";
        } else {
          direction = type === "number" ? "descending" : "ascending";
        }
        headers.forEach(function (other) { other.removeAttribute("aria-sort"); });
        th.setAttribute("aria-sort", direction);
        sortTable(table, index, type, direction);
        var order = type === "number"
          ? (direction === "ascending" ? "lowest first" : "highest first")
          : (direction === "ascending" ? "A to Z" : "Z to A");
        describe(table, "Sorted by " + label + ", " + order + ".");
      });
    });
  }

  function enableFilter(select) {
    var table = document.getElementById(select.getAttribute("data-sector-filter"));
    if (!table) {
      return;
    }
    select.addEventListener("change", function () {
      var sector = select.value;
      Array.prototype.forEach.call(table.tBodies[0].rows, function (row) {
        row.hidden = sector !== "" && row.getAttribute("data-sector") !== sector;
      });
      describe(table, sector ? "Filtered to " + sector + "." : "");
    });
  }

  function init() {
    Array.prototype.forEach.call(document.querySelectorAll("table[data-sortable]"), makeSortable);
    Array.prototype.forEach.call(document.querySelectorAll("select[data-sector-filter]"), enableFilter);
    Array.prototype.forEach.call(document.querySelectorAll("[data-table-tools]"), function (tools) {
      tools.hidden = false;
    });

    var summary = document.querySelector("[data-error-summary]");
    if (summary) {
      summary.focus();
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
