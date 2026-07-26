(() => {
    'use strict';

    const canvas = document.getElementById('dimension-chart');
    if (!canvas) return;

    let dimensions;
    try {
        dimensions = JSON.parse(canvas.dataset.dimensions || '{}');
    } catch (_error) {
        dimensions = {};
    }

    const entries = Object.entries(dimensions).map(([label, value]) => [
        label.replace(/_/g, ' ').replace(/\b\w/g, (letter) => letter.toUpperCase()),
        Math.max(0, Math.min(100, Number(value) || 0))
    ]);

    if (entries.length < 3) {
        canvas.hidden = true;
        return;
    }

    const context = canvas.getContext('2d');
    if (!context) return;

    function drawPolygon(points, fill, stroke, lineWidth = 1) {
        context.beginPath();
        points.forEach(([x, y], index) => {
            if (index === 0) context.moveTo(x, y);
            else context.lineTo(x, y);
        });
        context.closePath();
        if (fill) {
            context.fillStyle = fill;
            context.fill();
        }
        if (stroke) {
            context.strokeStyle = stroke;
            context.lineWidth = lineWidth;
            context.stroke();
        }
    }

    function pointFor(index, distance, centerX, centerY) {
        const angle = (-Math.PI / 2) + ((Math.PI * 2 * index) / entries.length);
        return [
            centerX + Math.cos(angle) * distance,
            centerY + Math.sin(angle) * distance
        ];
    }

    function renderChart() {
        const bounds = canvas.getBoundingClientRect();
        const cssWidth = Math.max(280, bounds.width);
        const cssHeight = Math.max(300, bounds.height || 320);
        const ratio = Math.min(window.devicePixelRatio || 1, 2);

        canvas.width = Math.round(cssWidth * ratio);
        canvas.height = Math.round(cssHeight * ratio);
        context.setTransform(ratio, 0, 0, ratio, 0, 0);
        context.clearRect(0, 0, cssWidth, cssHeight);

        const centerX = cssWidth / 2;
        const centerY = cssHeight / 2;
        const radius = Math.min(cssWidth, cssHeight) * 0.29;

        for (let level = 1; level <= 4; level += 1) {
            const levelRadius = radius * (level / 4);
            const points = entries.map((_entry, index) => pointFor(index, levelRadius, centerX, centerY));
            drawPolygon(points, level % 2 === 0 ? 'rgba(81, 53, 217, 0.025)' : null, 'rgba(81, 53, 217, 0.16)');
        }

        entries.forEach((_entry, index) => {
            const [x, y] = pointFor(index, radius, centerX, centerY);
            context.beginPath();
            context.moveTo(centerX, centerY);
            context.lineTo(x, y);
            context.strokeStyle = 'rgba(81, 53, 217, 0.15)';
            context.lineWidth = 1;
            context.stroke();
        });

        const scorePoints = entries.map((entry, index) => pointFor(index, radius * (entry[1] / 100), centerX, centerY));
        drawPolygon(scorePoints, 'rgba(81, 53, 217, 0.20)', '#5135d9', 2.5);

        scorePoints.forEach(([x, y]) => {
            context.beginPath();
            context.arc(x, y, 4.5, 0, Math.PI * 2);
            context.fillStyle = '#ffffff';
            context.fill();
            context.strokeStyle = '#b83d5b';
            context.lineWidth = 3;
            context.stroke();
        });

        context.fillStyle = '#293147';
        context.font = '600 12px system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
        context.textBaseline = 'middle';

        entries.forEach(([label, value], index) => {
            const [x, y] = pointFor(index, radius + 34, centerX, centerY);
            const maxLabelWidth = Math.min(130, cssWidth * 0.32);
            context.textAlign = Math.abs(x - centerX) < 12 ? 'center' : x > centerX ? 'left' : 'right';
            context.fillText(`${label} ${Math.round(value)}`, x, y, maxLabelWidth);
        });
    }

    let resizeTimer;
    window.addEventListener('resize', () => {
        window.clearTimeout(resizeTimer);
        resizeTimer = window.setTimeout(renderChart, 120);
    });

    renderChart();
})();
