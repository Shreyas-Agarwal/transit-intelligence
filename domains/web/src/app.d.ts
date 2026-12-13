/// <reference types="@sveltejs/kit" />
/// <reference types="vite/client" />

interface ImportMetaEnv {
	/** `static` for the public site, which reads exported files (ADR 0020). */
	readonly PUBLIC_DATA_MODE?: string;
}
