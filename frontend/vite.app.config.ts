import {defineConfig} from 'vite';
import vue from '@vitejs/plugin-vue';
import {readFileSync} from 'node:fs';
import {execFileSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';

const hashLicense = new URL('./node_modules/@noble/hashes/LICENSE', import.meta.url);
function checkoutSha() {
  try {
    return execFileSync('git',['rev-parse','HEAD'],{cwd:fileURLToPath(new URL('.',import.meta.url)),encoding:'utf8'}).trim();
  } catch {
    return '';
  }
}
const buildIdentity = {
  sha: process.env.GITHUB_SHA || null,
  checkout_sha: checkoutSha(),
  build_origin: process.env.GITHUB_ACTIONS === 'true' ? 'github-actions' : 'local-check',
};

export default defineConfig({
  plugins:[vue()],base:'/app/',
  define:{'__VUE_APP_BUILD_IDENTITY__':JSON.stringify(JSON.stringify(buildIdentity))},
  build:{outDir:'../static/vue-app',emptyOutDir:true,manifest:'manifest.json',
    rollupOptions:{
      external:id=>id.startsWith('/static/vendor/uppy/'),
      output:{banner:chunk=>chunk.moduleIds.some(id=>id.includes('/node_modules/@noble/hashes/'))
        ? `/*!\n${readFileSync(hashLicense,'utf8')}\n*/` : ''},
    },
    commonjsOptions:{include:[/node_modules/,/vendor[\\/]echarts[\\/]echarts\.min\.js$/]}},
});
