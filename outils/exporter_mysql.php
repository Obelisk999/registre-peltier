<?php
// Exporte l'ancienne base MySQL/MariaDB en JSON (lecture seule, ne modifie rien).
// Usage : php exporter_mysql.php <dossier de l'ancienne version PHP> <fichier de sortie>
if (PHP_SAPI !== 'cli') { http_response_code(404); exit; }
if ($argc !== 3) { fwrite(STDERR, "Usage : php exporter_mysql.php <dossier PHP> <sortie.json>\n"); exit(1); }

require $argv[1] . '/classes/Database.php';
$pdo = Database::getConnection();

$tournees = $pdo->query('SELECT * FROM tournees ORDER BY id')->fetchAll();
$total = 0;
foreach (['evacuations', 'chargements', 'transports'] as $table) {
    $st = $pdo->prepare("SELECT * FROM $table WHERE tournee_id = ? ORDER BY id");
    foreach ($tournees as &$t) {
        $st->execute([$t['id']]);
        $t[$table] = $st->fetchAll();
        $total += count($t[$table]);
    }
    unset($t);
}

$json = json_encode(['registre' => 'registre_peltier', 'tournees' => $tournees],
    JSON_UNESCAPED_UNICODE | JSON_PRETTY_PRINT | JSON_THROW_ON_ERROR);
if (file_put_contents($argv[2], $json) === false) { exit(1); }
echo count($tournees), " tournees et $total lignes exportees dans {$argv[2]}\n";
