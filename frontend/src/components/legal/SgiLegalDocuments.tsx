export const SGI_TERMS_VERSION = '2026-12'
export const SGI_RESPONSIBILITY_VERSION = '2026-12'

export function SgiTermsOfUseContent() {
  return (
    <div className="flex flex-col gap-4 text-xs leading-relaxed text-[var(--color-text-muted)]">
      <div className="rounded-lg p-3 bg-[var(--color-surface-offset)] border border-[var(--color-border)] text-[var(--color-text)]">
        <p className="font-semibold text-sm mb-1 text-[var(--color-primary)]">
          Termo de Uso — SG Investimentos (SGI v2)
        </p>
        <p className="text-[11px] text-[var(--color-text-muted)]">
          Versão {SGI_TERMS_VERSION} · Última atualização: Dezembro de 2026. Leia atentamente todas as cláusulas antes de aceitar.
        </p>
      </div>

      <section>
        <h4 className="font-bold text-[var(--color-text)] mb-1">1. Objeto e Funcionalidades do Sistema</h4>
        <p>
          O <strong>SG Investimentos (SGI)</strong> é uma plataforma tecnológica de organização patrimonial e acompanhamento
          gerencial de carteiras de investimentos, abrangendo ações, FIIs, ETFs, BDRs, renda fixa, Tesouro Direto e ativos
          internacionais, além de recursos de rentabilidade (TWR), agenda de proventos, relatórios auxiliares de IRPF,
          comparadores e análises assistidas por Inteligência Artificial.
        </p>
      </section>

      <section>
        <h4 className="font-bold text-[var(--color-text)] mb-1">2. Cadastro, Autenticação e Acesso Federado</h4>
        <p>
          O acesso ao SGI pode ocorrer por cadastro local (e-mail e senha), <strong>Google OAuth 2.0</strong> ou
          autenticação única do ecossistema (<strong>Authentik SSO / OIDC</strong>). Independentemente do método de login
          escolhido, o uso do sistema está condicionado ao aceite expresso deste Termo de Uso e do Termo de Responsabilidades
          no primeiro acesso.
        </p>
      </section>

      <section>
        <h4 className="font-bold text-[var(--color-text)] mb-1">3. Integração Opcional com Open Finance (Meu Pluggy)</h4>
        <p>
          O SGI permite importar posições de investimentos conectadas opcionalmente pelo usuário por meio da integração com o
          <strong> SG Finanças Pessoais (SGF)</strong> utilizando sua conta pessoal gratuita no <strong>Meu Pluggy</strong>{' '}
          (Open Finance Brasil). O sistema <strong>nunca solicita nem armazena senhas bancárias ou CPF</strong>, opera em
          modo <strong>estritamente somente leitura</strong> (não realiza movimentações financeiras) e o consentimento pode ser
          revogado a qualquer momento no aplicativo do seu banco, no Meu Pluggy ou nas configurações do SGF.
        </p>
      </section>

      <section>
        <h4 className="font-bold text-[var(--color-text)] mb-1">4. Privacidade, Armazenamento e Transparência (LGPD)</h4>
        <p>
          Os dados cadastrados ficam isolados por usuário em banco de dados PostgreSQL hospedado em infraestrutura dedicada
          com criptografia em trânsito (HTTPS/TLS) e proteção criptográfica de senhas e credenciais de integração. O usuário
          está ciente de que a infraestrutura é operada em ambiente privado/familiar administrado pelo mantenedor do sistema
          para fins de manutenção técnica, backups e segurança. Em conformidade com a LGPD, o usuário pode exportar seus dados
          ou solicitar a exclusão definitiva de sua conta e registros a qualquer momento em <em>Configurações</em>.
        </p>
      </section>

      <section>
        <h4 className="font-bold text-[var(--color-text)] mb-1">5. Uso Adequado, Segurança e Atualizações</h4>
        <p>
          O usuário compromete-se a utilizar a plataforma de forma lícita e pessoal, manter o sigilo de suas credenciais e,
          sempre que possível, ativar a autenticação em dois fatores (MFA/2FA). Estes termos podem ser atualizados caso novas
          funcionalidades ou requisitos legais sejam incorporados, ocasião em que um novo aceite poderá ser solicitado.
        </p>
      </section>
    </div>
  )
}

export function SgiResponsibilityTermContent() {
  return (
    <div className="flex flex-col gap-4 text-xs leading-relaxed text-[var(--color-text-muted)]">
      <div className="rounded-lg p-3 bg-[var(--color-surface-offset)] border border-[var(--color-border)] text-[var(--color-text)]">
        <p className="font-semibold text-sm mb-1 text-[var(--color-primary)]">
          Termo de Responsabilidades e Isenção — SG Investimentos (SGI v2)
        </p>
        <p className="text-[11px] text-[var(--color-text-muted)]">
          Versão {SGI_RESPONSIBILITY_VERSION} · Última atualização: Dezembro de 2026.
        </p>
      </div>

      <section>
        <h4 className="font-bold text-[var(--color-text)] mb-1">1. Natureza Informativa — Não é Consultoria Financeira</h4>
        <p>
          O SGI <strong>não é</strong> instituição financeira, corretora de valores, gestora, consultoria de investimentos
          ou casa de análise, e não é regulado pela CVM ou pelo Banco Central do Brasil. Nenhum gráfico, indicador, alerta ou
          texto gerado por <strong>Inteligência Artificial</strong> na plataforma constitui recomendação de compra, venda,
          manutenção ou alocação de ativos.
        </p>
      </section>

      <section>
        <h4 className="font-bold text-[var(--color-text)] mb-1">2. Responsabilidade Exclusiva pelos Dados e Lançamentos</h4>
        <p>
          Todas as informações lançadas manualmente ou importadas (planilhas B3, Notas de Corretagem Sinacor, CSV ou Open
          Finance) — incluindo quantidades, preços médios, taxas, datas e eventos corporativos — são de{' '}
          <strong>responsabilidade exclusiva do usuário</strong>. Cabe ao usuário conferir periodicamente sua carteira frente
          aos extratos oficiais das corretoras e da B3.
        </p>
      </section>

      <section>
        <h4 className="font-bold text-[var(--color-text)] mb-1">3. Cotações, Benchmarks e Provedores de Terceiros</h4>
        <p>
          Cotações de mercado, taxas de câmbio (PTAX), índices macroeconômicos (CDI, IPCA, Selic, IBOVESPA), proventos e
          fundamentos são obtidos de fontes públicas e provedores externos (B3, Banco Central, Tesouro Transparente, BRAPI e
          provedores internacionais). Tais dados podem apresentar atrasos (delays), falhas temporárias, divergências de
          arredondamento ou indisponibilidade fora do controle do SGI.
        </p>
      </section>

      <section>
        <h4 className="font-bold text-[var(--color-text)] mb-1">4. Cálculos Fiscais (IRPF) e Obrigações Tributárias</h4>
        <p>
          Os demonstrativos de bens e direitos, apuração de ganho de capital, regras de isenção e compensação de prejuízos
          exibidos no SGI são <strong>ferramentas meramente auxiliares</strong>. Eles <strong>não substituem</strong> os
          informes de rendimentos oficiais, notas de corretagem, extratos da B3/Tesouro Direto ou o acompanhamento de um
          contador habilitado. O pagamento de DARFs e o cumprimento de obrigações fiscais são de responsabilidade exclusiva do
          usuário.
        </p>
      </section>

      <section>
        <h4 className="font-bold text-[var(--color-text)] mb-1">5. Isenção de Responsabilidade</h4>
        <p>
          Em nenhuma hipótese os desenvolvedores, mantenedores ou operadores do SGI serão responsabilizados por decisões de
          investimento, perdas financeiras, lucros cessantes, divergências fiscais, multas ou indisponibilidades técnicas
          decorrentes do uso da plataforma. O uso do SGI ocorre por livre escolha e sob{' '}
          <strong>risco exclusivo do usuário</strong>.
        </p>
      </section>
    </div>
  )
}
