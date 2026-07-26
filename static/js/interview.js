(() => {
    'use strict';

    const form = document.getElementById('interview-form');
    if (!form) return;

    const panels = Array.from(form.querySelectorAll('[data-question-panel]'));
    if (!panels.length) return;

    const controls = document.getElementById('interview-controls');
    const previousButton = document.getElementById('previous-question');
    const nextButton = document.getElementById('next-question');
    const submitButton = document.getElementById('submit-interview');
    const fallbackSubmit = form.querySelector('[data-fallback-submit]');
    const progress = document.getElementById('question-progress');
    const progressFill = document.getElementById('question-progress-fill');
    const currentNumber = document.getElementById('current-question-number');
    const loadingOverlay = document.getElementById('evaluation-loading');
    const speechUnavailable = document.getElementById('speech-unavailable');
    const interviewId = form.dataset.interviewId || 'current';
    const storageKey = `ai-interview:${interviewId}:answers`;
    let currentIndex = 0;
    let activeRecognition = null;
    let activeSpeechButton = null;

    const safeStorage = {
        read() {
            try {
                return JSON.parse(window.localStorage.getItem(storageKey) || '{}');
            } catch (_error) {
                return {};
            }
        },
        write(value) {
            try {
                window.localStorage.setItem(storageKey, JSON.stringify(value));
            } catch (_error) {
                // Private browsing and strict browser settings can disable storage.
            }
        }
    };

    const storedAnswers = safeStorage.read();
    panels.forEach((panel) => {
        const input = panel.querySelector('[data-answer-input]');
        if (!input) return;
        const questionId = panel.dataset.questionId;
        if (!input.value.trim() && storedAnswers[questionId]) {
            input.value = storedAnswers[questionId];
        }
    });

    function countWords(value) {
        const trimmed = value.trim();
        return trimmed ? trimmed.split(/\s+/).length : 0;
    }

    function updateWordCount(input) {
        const panel = input.closest('[data-question-panel]');
        const output = panel ? panel.querySelector('[data-word-count]') : null;
        if (!output) return;
        const count = countWords(input.value);
        output.textContent = `${count} ${count === 1 ? 'word' : 'words'}`;
    }

    function saveAnswer(input) {
        const panel = input.closest('[data-question-panel]');
        if (!panel) return;
        const answers = safeStorage.read();
        answers[panel.dataset.questionId] = input.value;
        safeStorage.write(answers);
    }

    function setPanel(index, shouldFocus = true) {
        currentIndex = Math.max(0, Math.min(index, panels.length - 1));

        panels.forEach((panel, panelIndex) => {
            const isCurrent = panelIndex === currentIndex;
            panel.hidden = !isCurrent;
            panel.classList.toggle('is-active', isCurrent);
        });

        const displayedNumber = currentIndex + 1;
        const percentage = (displayedNumber / panels.length) * 100;
        currentNumber.textContent = String(displayedNumber);
        progress.setAttribute('aria-valuenow', String(displayedNumber));
        progressFill.style.width = `${percentage}%`;

        previousButton.disabled = currentIndex === 0;
        nextButton.hidden = currentIndex === panels.length - 1;
        submitButton.hidden = currentIndex !== panels.length - 1;

        if (shouldFocus) {
            const heading = panels[currentIndex].querySelector('h2');
            window.requestAnimationFrame(() => {
                panels[currentIndex].scrollIntoView({ behavior: 'smooth', block: 'start' });
                if (heading) heading.focus({ preventScroll: true });
            });
        }
    }

    function validatePanel(index) {
        const input = panels[index].querySelector('[data-answer-input]');
        if (!input) return true;

        input.setCustomValidity('');
        if (!input.value.trim()) {
            input.setCustomValidity('Please answer this question before continuing.');
            input.reportValidity();
            input.focus();
            return false;
        }
        return true;
    }

    function stopRecognition() {
        if (activeRecognition) {
            try {
                activeRecognition.stop();
            } catch (_error) {
                // Recognition may already have stopped.
            }
        }
    }

    form.classList.add('is-enhanced');
    form.noValidate = true;
    controls.hidden = false;
    fallbackSubmit.hidden = true;

    form.querySelectorAll('[data-answer-input]').forEach((input) => {
        updateWordCount(input);
        input.addEventListener('input', () => {
            input.setCustomValidity('');
            updateWordCount(input);
            saveAnswer(input);
        });
    });

    previousButton.addEventListener('click', () => {
        stopRecognition();
        setPanel(currentIndex - 1);
    });

    nextButton.addEventListener('click', () => {
        if (!validatePanel(currentIndex)) return;
        stopRecognition();
        setPanel(currentIndex + 1);
    });

    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    const speechButtons = Array.from(form.querySelectorAll('[data-speech-button]'));

    function resetSpeechButton(button, statusText) {
        if (!button) return;
        button.setAttribute('aria-pressed', 'false');
        button.classList.remove('is-listening');
        const label = button.querySelector('[data-speech-label]');
        const panel = button.closest('[data-question-panel]');
        const status = panel ? panel.querySelector('[data-speech-status]') : null;
        if (label) label.textContent = 'Speak answer';
        if (status && statusText) status.textContent = statusText;
    }

    if (!SpeechRecognition) {
        speechButtons.forEach((button) => {
            button.disabled = true;
            button.title = 'Voice input is not supported in this browser';
            resetSpeechButton(button, 'Voice input is unavailable. Type your answer instead.');
        });
        if (speechUnavailable) speechUnavailable.hidden = false;
    } else {
        speechButtons.forEach((button) => {
            button.addEventListener('click', () => {
                if (activeSpeechButton === button && activeRecognition) {
                    stopRecognition();
                    return;
                }

                stopRecognition();
                if (activeSpeechButton) resetSpeechButton(activeSpeechButton, 'Voice input stopped.');

                const target = document.getElementById(button.dataset.target);
                const panel = button.closest('[data-question-panel]');
                const status = panel.querySelector('[data-speech-status]');
                const mode = panel.querySelector('[data-input-mode]');
                const label = button.querySelector('[data-speech-label]');
                const recognition = new SpeechRecognition();
                const baseText = target.value.trim();

                recognition.lang = 'en-US';
                recognition.continuous = false;
                recognition.interimResults = true;
                recognition.maxAlternatives = 1;

                recognition.onstart = () => {
                    activeRecognition = recognition;
                    activeSpeechButton = button;
                    button.setAttribute('aria-pressed', 'true');
                    button.classList.add('is-listening');
                    label.textContent = 'Stop listening';
                    status.textContent = 'Listening… Speak naturally, then pause when you are finished.';
                };

                recognition.onresult = (event) => {
                    let transcript = '';
                    let hasFinalResult = false;
                    for (let index = 0; index < event.results.length; index += 1) {
                        transcript += event.results[index][0].transcript;
                        hasFinalResult = hasFinalResult || event.results[index].isFinal;
                    }
                    target.value = `${baseText}${baseText && transcript ? ' ' : ''}${transcript}`.trim();
                    if (hasFinalResult) mode.value = 'voice';
                    target.dispatchEvent(new Event('input', { bubbles: true }));
                };

                recognition.onerror = (event) => {
                    const friendlyMessage = event.error === 'not-allowed'
                        ? 'Microphone access was blocked. Allow access or type your answer.'
                        : 'Voice input stopped unexpectedly. Your captured text is still available.';
                    status.textContent = friendlyMessage;
                };

                recognition.onend = () => {
                    resetSpeechButton(button, target.value.trim()
                        ? 'Voice input stopped. Review or edit the transcript before continuing.'
                        : 'Voice input stopped. Try again or type your answer.');
                    activeRecognition = null;
                    activeSpeechButton = null;
                    target.focus();
                };

                try {
                    recognition.start();
                } catch (_error) {
                    resetSpeechButton(button, 'Voice input could not start. Please try again.');
                }
            });
        });
    }

    form.addEventListener('submit', (event) => {
        const firstInvalidIndex = panels.findIndex((panel) => {
            const input = panel.querySelector('[data-answer-input]');
            return input && !input.value.trim();
        });

        if (firstInvalidIndex !== -1) {
            event.preventDefault();
            setPanel(firstInvalidIndex);
            window.requestAnimationFrame(() => validatePanel(firstInvalidIndex));
            return;
        }

        stopRecognition();
        if (loadingOverlay) loadingOverlay.hidden = false;
        submitButton.disabled = true;
        previousButton.disabled = true;
        nextButton.disabled = true;
        document.body.classList.add('is-busy');
    });

    document.addEventListener('visibilitychange', () => {
        if (document.hidden) stopRecognition();
    });

    setPanel(0, false);
})();
