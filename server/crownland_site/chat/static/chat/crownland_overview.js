(function () {
  document.addEventListener('DOMContentLoaded', function () {
    const overviewPage = document.querySelector('.overview-page');
    if (!overviewPage) {
      return;
    }

    let currentActiveViewId = 'main-scrolling-view';
    const transitionDuration = 500;

    function resetAgentAnimations(view) {
      const cards = view.querySelectorAll('.agents-grid .system-card');
      cards.forEach((card) => {
        card.style.animation = 'none';
        requestAnimationFrame(() => {
          card.style.animation = '';
        });
      });
    }

    function showView(viewId, direction) {
      if (viewId === currentActiveViewId) {
        return;
      }

      const targetView = document.getElementById(viewId);
      const currentView = document.getElementById(currentActiveViewId);

      if (!targetView) {
        console.error('View not found:', viewId);
        return;
      }

      let currentAnimClass = '';
      let targetAnimClass = '';

      if (direction === 'forward') {
        currentAnimClass = 'slide-out-left';
        targetAnimClass = 'slide-in-right';
      } else if (direction === 'back') {
        currentAnimClass = 'slide-out-right';
        targetAnimClass = 'slide-in-left';
      }

      if (currentView) {
        currentView.classList.add(currentAnimClass);
      }

      targetView.classList.add('active', targetAnimClass);
      currentActiveViewId = viewId;

      setTimeout(() => {
        if (currentView) {
          currentView.classList.remove('active', currentAnimClass);
        }

        targetView.classList.remove(targetAnimClass);

        if (direction === 'forward') {
          targetView.scrollTop = 0;
        }

        if (viewId === 'details-view-3') {
          resetAgentAnimations(targetView);
        }
      }, transitionDuration);
    }

    window.showView = showView;

    const initialView = document.getElementById(currentActiveViewId);
    if (initialView) {
      initialView.classList.add('active');
    }

    const scrollElements = overviewPage.querySelectorAll('.animate-on-scroll');
    const scrollContainer = overviewPage.querySelector('.scroll-container');

    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            entry.target.classList.add('in-view');
          } else {
            entry.target.classList.remove('in-view');
          }
        });
      },
      {
        root: scrollContainer || null,
        threshold: 0.2,
      },
    );

    scrollElements.forEach((el) => observer.observe(el));

    const images = overviewPage.querySelectorAll('img');
    const placeholders = [
      'assets/governance-flow.svg',
      'assets/ethics-calculus.svg',
      'assets/architecture-agents.svg',
      'assets/core-charter-header.svg',
      'assets/ethics-calculus-detail.svg',
    ];

    let idx = 0;
    images.forEach((img) => {
      if (img.src.includes('googleusercontent')) {
        if (placeholders[idx]) {
          img.src = placeholders[idx];
          idx += 1;
        }
      }
    });

  });
})();
