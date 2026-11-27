import numpy as np
import streamlit as st


def main() -> None:
    st.set_page_config(page_title="Radar Rebels")
    st.title("Signal explorer")
    frequency = st.slider("Frequency (Hz)", min_value=1, max_value=20, value=5)

    time = np.linspace(0, 1, 501)
    amplitude = np.sin(2 * np.pi * frequency * time)
    st.line_chart(
        {"Time (s)": time, "Amplitude": amplitude}, x="Time (s)", y="Amplitude"
    )


if __name__ == "__main__":
    main()
