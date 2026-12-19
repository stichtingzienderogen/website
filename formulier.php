<?php
// Verstuurt het formulier "Aanmelden om glazen in te slijpen" per e-mail naar de stichting.
// Werkt op de eigen (PHP-)hosting van de stichting; in het concept wordt er niets verstuurd.
$naar = 'info@stichtingzienderogen.nl';
if ($_SERVER['REQUEST_METHOD'] !== 'POST' || !empty($_POST['website'])) { header('Location: /'); exit; }
$veld = function ($n, $max = 200) { return trim(mb_substr(str_replace(["\r", "\n"], ' ', (string)($_POST[$n] ?? '')), 0, $max)); };
$naam = $veld('naam'); $email = $veld('email'); $tel = $veld('telefoon', 40); $winkel = $veld('winkel');
$bericht = trim(mb_substr((string)($_POST['bericht'] ?? ''), 0, 4000));
if ($naam === '' || $winkel === '' || !filter_var($email, FILTER_VALIDATE_EMAIL)) { header('Location: /aanmeldformulier-inslijpen/?fout=1'); exit; }
$tekst = "Nieuwe aanmelding om glazen in te slijpen (via de website)\n\n"
       . "Naam: $naam\nE-mail: $email\nTelefoon: $tel\nWinkel: $winkel\n\nVragen of opmerkingen:\n$bericht\n";
$kop = "From: Website Stichting Zienderogen <$naar>\r\nReply-To: $email\r\nContent-Type: text/plain; charset=UTF-8";
$ok = mail($naar, '=?UTF-8?B?' . base64_encode("Aanmelding inslijpen: $winkel") . '?=', $tekst, $kop);
header('Location: ' . ($ok ? '/bedankt/' : '/aanmeldformulier-inslijpen/?fout=1'));
